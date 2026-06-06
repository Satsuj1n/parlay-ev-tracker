"""Especificacao (via testes) da liquidacao de combinadas.

Estes testes definem o comportamento que settle_parlay deve ter.
Estao em RED ate a implementacao ser escrita.
"""

from datetime import datetime

import pytest

from parlay_ev_tracker.core.settlement import settle_parlay
from parlay_ev_tracker.domain.models import Bet, BetStatus, Leg, Outcome

pytestmark = pytest.mark.unit


def _bet(*odds: float, stake: float = 10.0) -> Bet:
    """Helper: monta uma combinada com pernas de odds dadas."""
    legs = tuple(Leg(market="m", selection="s", odds=o) for o in odds)
    return Bet(legs=legs, stake=stake, placed_at=datetime(2026, 6, 5))


class TestSettleParlay:
    def test_all_legs_win_pays_full_combined_odds(self) -> None:
        bet = _bet(2.0, 3.0, stake=10.0)  # combinada 6.0
        result = settle_parlay(bet, [Outcome.WIN, Outcome.WIN])
        assert result.status is BetStatus.WIN
        assert result.effective_odds == pytest.approx(6.0)
        assert result.payout == pytest.approx(60.0)
        assert result.profit == pytest.approx(50.0)

    def test_any_leg_lose_loses_whole_bet(self) -> None:
        bet = _bet(2.0, 3.0, 4.0, stake=10.0)
        result = settle_parlay(bet, [Outcome.WIN, Outcome.LOSE, Outcome.WIN])
        assert result.status is BetStatus.LOSE
        assert result.payout == pytest.approx(0.0)
        assert result.profit == pytest.approx(-10.0)

    def test_void_leg_is_excluded_rest_must_win(self) -> None:
        # perna VOID vira odd 1.0 -> combinada efetiva = 2.0 * 3.0 (a do meio sai)
        bet = _bet(2.0, 5.0, 3.0, stake=10.0)
        result = settle_parlay(bet, [Outcome.WIN, Outcome.VOID, Outcome.WIN])
        assert result.status is BetStatus.WIN
        assert result.effective_odds == pytest.approx(6.0)
        assert result.payout == pytest.approx(60.0)
        assert result.profit == pytest.approx(50.0)

    def test_all_legs_void_returns_stake(self) -> None:
        bet = _bet(2.0, 3.0, stake=10.0)
        result = settle_parlay(bet, [Outcome.VOID, Outcome.VOID])
        assert result.status is BetStatus.VOID
        assert result.payout == pytest.approx(10.0)
        assert result.profit == pytest.approx(0.0)

    def test_outcome_count_must_match_legs(self) -> None:
        bet = _bet(2.0, 3.0)
        with pytest.raises(ValueError):
            settle_parlay(bet, [Outcome.WIN])


# --- Edge cases adicionais (cruzamentos de ramos que a spec testa isolada) ---
#
# Funcoes standalone module-level (nao metodos de classe). Cobrem precedencias
# entre ramos que os 5 testes da spec e o test_settlement_edge.py nao exercitam.


def test_lose_beats_all_void() -> None:
    # Cruzamento de precedencia: LOSE vs ramo de push/VOID.
    # [LOSE, VOID] nao tem nenhuma WIN, entao uma impl que checasse
    # "sem winning_odds -> devolve stake (VOID)" ANTES de checar LOSE
    # devolveria a stake erroneamente. LOSE precisa vencer o ramo de push.
    bet = _bet(2.0, 3.0, stake=10.0)
    result = settle_parlay(bet, [Outcome.LOSE, Outcome.VOID])
    assert result.status is BetStatus.LOSE
    assert result.payout == pytest.approx(0.0)
    assert result.profit == pytest.approx(-10.0)


def test_void_on_high_odds_leg_is_truly_excluded() -> None:
    # A perna VOID e a de odd ALTA (5.0). Se a impl nao a excluisse, a
    # effective_odds seria 10.0 (2.0*5.0); o correto e 2.0 (so a unica WIN).
    # Mata o falso-positivo de testes onde a VOID tem odd "neutra".
    bet = _bet(2.0, 5.0, stake=10.0)
    result = settle_parlay(bet, [Outcome.WIN, Outcome.VOID])
    assert result.status is BetStatus.WIN
    assert result.effective_odds == pytest.approx(2.0)
    assert result.payout == pytest.approx(20.0)
    assert result.profit == pytest.approx(10.0)


def test_lose_short_circuits_before_void_math() -> None:
    # Mistura WIN + LOSE + VOID na mesma combinada (sem PENDING).
    # Garante que um unico LOSE derruba tudo antes de qualquer calculo de
    # odds envolvendo as pernas VOID/WIN.
    bet = _bet(2.0, 3.0, 4.0, stake=10.0)
    result = settle_parlay(bet, [Outcome.WIN, Outcome.LOSE, Outcome.VOID])
    assert result.status is BetStatus.LOSE
    assert result.payout == pytest.approx(0.0)
    assert result.profit == pytest.approx(-10.0)
