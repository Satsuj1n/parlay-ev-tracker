"""Especificacao (via testes) do gateway de persistencia SQLite.

Testes de integracao (tocam I/O: sqlite em disco via tmp_path ou ':memory:').
A garantia central e o round-trip: o que entra como ParsedBet sai identico,
preservando ordem de insercao das combinadas E ordem das pernas (leg_index).
"""

from datetime import datetime

import pytest

from parlay_ev_tracker.domain.models import Bet, Leg, Outcome, ParsedBet
from parlay_ev_tracker.gateways.sqlite_gateway import (
    connect,
    init_db,
    load_parsed_bets,
    load_parsed_bets_from_db,
    save_parsed_bets,
    save_parsed_bets_to_db,
)

pytestmark = pytest.mark.integration


def _parsed(
    odds_outcomes: list[tuple[float, Outcome]],
    stake: float = 10.0,
    note: str = "",
    placed_at: datetime = datetime(2026, 6, 5),
    market: str = "m",
    selection: str = "s",
    event: str = "",
    market_odds: tuple[float, ...] = (),
) -> ParsedBet:
    """Monta um ParsedBet com uma perna por (odds, outcome)."""
    legs = tuple(
        Leg(
            market=market,
            selection=selection,
            odds=o,
            event=event,
            market_odds=market_odds,
        )
        for o, _ in odds_outcomes
    )
    bet = Bet(legs=legs, stake=stake, placed_at=placed_at, note=note)
    return ParsedBet(bet=bet, outcomes=tuple(oc for _, oc in odds_outcomes))


def _memory_db():
    conn = connect(":memory:")
    init_db(conn)
    return conn


class TestRoundTrip:
    def test_single_bet_round_trips(self) -> None:
        conn = _memory_db()
        original = [_parsed([(1.8, Outcome.WIN), (1.9, Outcome.LOSE)], stake=25.0, note="hello")]
        save_parsed_bets(conn, original)

        loaded = load_parsed_bets(conn)

        assert len(loaded) == 1
        pb = loaded[0]
        assert pb.bet.stake == pytest.approx(25.0)
        assert pb.bet.note == "hello"
        assert pb.bet.placed_at == datetime(2026, 6, 5)
        assert [leg.odds for leg in pb.bet.legs] == pytest.approx([1.8, 1.9])
        assert pb.outcomes == (Outcome.WIN, Outcome.LOSE)

    def test_round_trip_with_market_odds(self) -> None:
        conn = _memory_db()
        original = [
            _parsed(
                [(1.8, Outcome.WIN)],
                market_odds=(1.8, 2.05),
                event="Flamengo x Palmeiras",
            )
        ]
        save_parsed_bets(conn, original)

        loaded = load_parsed_bets(conn)

        leg = loaded[0].bet.legs[0]
        assert leg.market_odds == pytest.approx((1.8, 2.05))
        assert leg.event == "Flamengo x Palmeiras"

    def test_round_trip_without_market_odds(self) -> None:
        # tupla vazia -> string vazia no banco -> () de volta (sem market_odds)
        conn = _memory_db()
        save_parsed_bets(conn, [_parsed([(2.0, Outcome.WIN)])])

        loaded = load_parsed_bets(conn)

        assert loaded[0].bet.legs[0].market_odds == ()

    def test_round_trip_three_way_market_odds(self) -> None:
        conn = _memory_db()
        save_parsed_bets(conn, [_parsed([(2.5, Outcome.WIN)], market_odds=(2.5, 3.2, 2.9))])

        loaded = load_parsed_bets(conn)

        assert loaded[0].bet.legs[0].market_odds == pytest.approx((2.5, 3.2, 2.9))


class TestOrdering:
    def test_multiple_bets_preserve_insertion_order(self) -> None:
        conn = _memory_db()
        original = [
            _parsed([(2.0, Outcome.WIN)], stake=10.0, note="first"),
            _parsed([(3.0, Outcome.LOSE)], stake=20.0, note="second"),
            _parsed([(4.0, Outcome.VOID)], stake=30.0, note="third"),
        ]
        save_parsed_bets(conn, original)

        loaded = load_parsed_bets(conn)

        assert [pb.bet.note for pb in loaded] == ["first", "second", "third"]
        assert [pb.bet.stake for pb in loaded] == pytest.approx([10.0, 20.0, 30.0])

    def test_legs_preserve_order_via_leg_index(self) -> None:
        # pernas com odds crescentes: a ordem so se mantem se leg_index for usado
        conn = _memory_db()
        save_parsed_bets(
            conn,
            [
                _parsed(
                    [
                        (1.5, Outcome.WIN),
                        (2.5, Outcome.LOSE),
                        (3.5, Outcome.WIN),
                        (4.5, Outcome.VOID),
                    ]
                )
            ],
        )

        legs = load_parsed_bets(conn)[0].bet.legs
        assert [leg.odds for leg in legs] == pytest.approx([1.5, 2.5, 3.5, 4.5])

    def test_appended_bets_keep_global_order(self) -> None:
        # dois saves separados: o segundo append vem DEPOIS do primeiro
        conn = _memory_db()
        save_parsed_bets(conn, [_parsed([(2.0, Outcome.WIN)], note="batch1")])
        save_parsed_bets(conn, [_parsed([(3.0, Outcome.LOSE)], note="batch2")])

        loaded = load_parsed_bets(conn)

        assert [pb.bet.note for pb in loaded] == ["batch1", "batch2"]


class TestOutcomes:
    @pytest.mark.parametrize(
        "outcome",
        [Outcome.WIN, Outcome.LOSE, Outcome.VOID, Outcome.PENDING],
    )
    def test_every_outcome_round_trips(self, outcome: Outcome) -> None:
        conn = _memory_db()
        save_parsed_bets(conn, [_parsed([(2.0, outcome)])])

        loaded = load_parsed_bets(conn)

        assert loaded[0].outcomes == (outcome,)

    def test_mixed_outcomes_within_bet_round_trip(self) -> None:
        conn = _memory_db()
        save_parsed_bets(
            conn,
            [
                _parsed(
                    [
                        (2.0, Outcome.WIN),
                        (2.0, Outcome.LOSE),
                        (2.0, Outcome.VOID),
                        (2.0, Outcome.PENDING),
                    ]
                )
            ],
        )

        loaded = load_parsed_bets(conn)

        assert loaded[0].outcomes == (
            Outcome.WIN,
            Outcome.LOSE,
            Outcome.VOID,
            Outcome.PENDING,
        )


class TestEmpty:
    def test_save_empty_list_is_noop(self) -> None:
        conn = _memory_db()
        save_parsed_bets(conn, [])

        assert load_parsed_bets(conn) == []

    def test_load_from_empty_db_returns_empty_list(self) -> None:
        conn = _memory_db()  # schema criado, nenhuma linha

        assert load_parsed_bets(conn) == []

    def test_init_db_is_idempotent(self) -> None:
        # IF NOT EXISTS: chamar de novo nao apaga dados nem estoura
        conn = _memory_db()
        save_parsed_bets(conn, [_parsed([(2.0, Outcome.WIN)])])
        init_db(conn)

        assert len(load_parsed_bets(conn)) == 1


class TestConveniencePaths:
    def test_save_and_load_by_path_round_trips(self, tmp_path) -> None:
        db_path = tmp_path / "bets.db"
        original = [
            _parsed([(1.8, Outcome.WIN), (2.05, Outcome.LOSE)], stake=50.0, note="path"),
            _parsed([(2.5, Outcome.VOID)], stake=15.0, market_odds=(2.5, 3.2, 2.9)),
        ]
        save_parsed_bets_to_db(db_path, original)

        loaded = load_parsed_bets_from_db(db_path)

        assert len(loaded) == 2
        assert [pb.bet.note for pb in loaded] == ["path", ""]
        assert loaded[0].outcomes == (Outcome.WIN, Outcome.LOSE)
        assert loaded[1].bet.legs[0].market_odds == pytest.approx((2.5, 3.2, 2.9))

    def test_load_by_path_appends_across_calls(self, tmp_path) -> None:
        db_path = tmp_path / "bets.db"
        save_parsed_bets_to_db(db_path, [_parsed([(2.0, Outcome.WIN)], note="a")])
        save_parsed_bets_to_db(db_path, [_parsed([(3.0, Outcome.LOSE)], note="b")])

        loaded = load_parsed_bets_from_db(db_path)

        assert [pb.bet.note for pb in loaded] == ["a", "b"]

    def test_load_by_path_on_fresh_file_returns_empty(self, tmp_path) -> None:
        # arquivo inexistente: init_db cria o schema vazio -> [] (nao estoura)
        db_path = tmp_path / "absent.db"

        assert load_parsed_bets_from_db(db_path) == []


class TestErrorTranslation:
    """Erros de SQLite (DB corrompido / caminho invalido) viram ValueError na
    fronteira -- a CLI so conhece ValueError/OSError, nunca sqlite3.Error.
    """

    def test_load_from_non_sqlite_file_raises_value_error(self, tmp_path) -> None:
        garbage = tmp_path / "not.db"
        garbage.write_text("isto definitivamente nao e um banco sqlite\n" * 4)
        with pytest.raises(ValueError):
            load_parsed_bets_from_db(garbage)

    def test_load_from_directory_raises_value_error(self, tmp_path) -> None:
        with pytest.raises(ValueError):
            load_parsed_bets_from_db(tmp_path)  # diretorio, nao arquivo

    def test_save_to_unwritable_path_raises_value_error(self, tmp_path) -> None:
        bad = tmp_path / "dir_inexistente" / "bets.db"
        with pytest.raises(ValueError):
            save_parsed_bets_to_db(bad, [_parsed([(2.0, Outcome.WIN)])])
