"""Especificacao (via testes) do gateway de CSV.

A logica pura (load_parsed_bets) opera sobre dicts em memoria -- sem disco.
RED ate gateways/csv_gateway.py implementar load_parsed_bets.
"""

import pytest

from parlay_ev_tracker.domain.models import Outcome
from parlay_ev_tracker.gateways.csv_gateway import load_parsed_bets

pytestmark = pytest.mark.unit


def _row(
    bet_id: str = "1",
    stake: str = "10",
    odds: str = "2.0",
    outcome: str = "win",
    market: str = "m",
    selection: str = "s",
    event: str = "",
    placed_at: str = "2026-06-05",
) -> dict[str, str]:
    return {
        "bet_id": bet_id,
        "placed_at": placed_at,
        "stake": stake,
        "event": event,
        "market": market,
        "selection": selection,
        "odds": odds,
        "outcome": outcome,
    }


class TestLoadParsedBets:
    def test_groups_legs_into_one_bet(self) -> None:
        rows = [
            _row(bet_id="1", odds="1.8", outcome="win", market="corners"),
            _row(bet_id="1", odds="1.9", outcome="lose", market="goals"),
        ]
        parsed = load_parsed_bets(rows)
        assert len(parsed) == 1
        pb = parsed[0]
        assert len(pb.bet.legs) == 2
        assert pb.bet.legs[0].odds == pytest.approx(1.8)
        assert pb.bet.legs[0].market == "corners"
        assert pb.outcomes == (Outcome.WIN, Outcome.LOSE)
        assert pb.bet.stake == pytest.approx(10.0)

    def test_separates_distinct_bet_ids(self) -> None:
        rows = [_row(bet_id="1"), _row(bet_id="2"), _row(bet_id="2")]
        parsed = load_parsed_bets(rows)
        assert [len(p.bet.legs) for p in parsed] == [1, 2]

    def test_preserves_order_of_first_appearance(self) -> None:
        # bet 7 aparece primeiro (e tem 2 pernas), depois bet 3 (1 perna)
        rows = [_row(bet_id="7"), _row(bet_id="3"), _row(bet_id="7")]
        parsed = load_parsed_bets(rows)
        assert [len(p.bet.legs) for p in parsed] == [2, 1]

    def test_parses_outcome_case_insensitively(self) -> None:
        parsed = load_parsed_bets([_row(outcome="WIN"), _row(bet_id="2", outcome=" Void ")])
        assert parsed[0].outcomes == (Outcome.WIN,)
        assert parsed[1].outcomes == (Outcome.VOID,)

    def test_pending_outcome_is_allowed(self) -> None:
        # combos lancados mas nao resolvidos sao validos na entrada
        parsed = load_parsed_bets([_row(outcome="pending")])
        assert parsed[0].outcomes == (Outcome.PENDING,)

    def test_empty_rows_returns_empty_list(self) -> None:
        assert load_parsed_bets([]) == []

    def test_missing_column_raises(self) -> None:
        bad = _row()
        del bad["odds"]
        with pytest.raises(ValueError):
            load_parsed_bets([bad])

    def test_invalid_outcome_raises(self) -> None:
        with pytest.raises(ValueError):
            load_parsed_bets([_row(outcome="maybe")])

    def test_odds_at_or_below_one_raises(self) -> None:
        with pytest.raises(ValueError):
            load_parsed_bets([_row(odds="0.9")])

    def test_non_numeric_stake_raises(self) -> None:
        with pytest.raises(ValueError):
            load_parsed_bets([_row(stake="dez")])

    def test_inconsistent_stake_within_bet_raises(self) -> None:
        rows = [_row(bet_id="1", stake="10"), _row(bet_id="1", stake="20")]
        with pytest.raises(ValueError):
            load_parsed_bets(rows)


# --- Entrada hostil / fronteira (auditoria adversarial) --------------------


def test_truncated_row_missing_outcome_raises_valueerror() -> None:
    # DictReader preenche celulas faltantes com None numa linha curta.
    # Desejado: ValueError (capturavel pela CLI), NUNCA AttributeError.
    row = _row()
    row["outcome"] = None  # type: ignore[assignment]
    with pytest.raises(ValueError):
        load_parsed_bets([row])


def test_truncated_row_missing_placed_at_raises_valueerror() -> None:
    row = _row()
    row["placed_at"] = None  # type: ignore[assignment]
    with pytest.raises(ValueError):
        load_parsed_bets([row])


def test_non_finite_odds_raises() -> None:
    # float('inf') > 1.0 e True -> passaria o guard do Leg sem o check de finitude.
    with pytest.raises(ValueError):
        load_parsed_bets([_row(odds="inf")])


def test_nan_stake_raises() -> None:
    with pytest.raises(ValueError):
        load_parsed_bets([_row(stake="nan")])


def test_empty_bet_id_raises() -> None:
    # bet_id vazio nao pode fundir combinadas nao relacionadas silenciosamente.
    rows = [_row(bet_id="", market="a"), _row(bet_id="", market="b")]
    with pytest.raises(ValueError):
        load_parsed_bets(rows)


def test_event_column_is_optional() -> None:
    # 'event' nao esta em REQUIRED_COLUMNS (lido via row.get); guard de regressao.
    row = _row()
    del row["event"]
    parsed = load_parsed_bets([row])
    assert parsed[0].bet.legs[0].event == ""
