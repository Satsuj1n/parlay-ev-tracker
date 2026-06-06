"""Edge cases de liquidacao que os 5 testes da spec nao cobrem.

Estes testes documentam o comportamento da implementacao ATUAL de
settle_parlay: uma combinada com qualquer perna PENDING nao esta resolvida,
entao recusamos liquida-la (ValueError). PENDING tem precedencia sobre LOSE:
"liquidacao-final-apenas" > "dead-leg-kills-now".
"""

from datetime import datetime

import pytest

from parlay_ev_tracker.core.settlement import settle_parlay
from parlay_ev_tracker.domain.models import Bet, BetStatus, Leg, Outcome

pytestmark = pytest.mark.unit


def _bet(*odds: float, stake: float = 10.0) -> Bet:
    legs = tuple(Leg(market="m", selection="s", odds=o) for o in odds)
    return Bet(legs=legs, stake=stake, placed_at=datetime(2026, 6, 5))


# --- PENDING ---------------------------------------------------------------


def test_single_pending_leg_cannot_be_settled() -> None:
    # Combinada de 1 perna ainda em aberto nao tem resultado final.
    bet = _bet(2.0, stake=10.0)
    with pytest.raises(ValueError):
        settle_parlay(bet, [Outcome.PENDING])


def test_pending_alongside_wins_cannot_be_settled() -> None:
    # Mesmo com pernas WIN, uma perna em aberto impede a liquidacao.
    bet = _bet(2.0, 3.0, 4.0, stake=10.0)
    with pytest.raises(ValueError):
        settle_parlay(bet, [Outcome.WIN, Outcome.PENDING, Outcome.WIN])


def test_pending_takes_precedence_over_lose() -> None:
    # Decisao de design: PENDING vence LOSE -- recusa liquidar mesmo havendo
    # uma perna ja perdida (uma perna em aberto ainda pode virar VOID, etc).
    bet = _bet(2.0, 3.0, stake=10.0)
    with pytest.raises(ValueError):
        settle_parlay(bet, [Outcome.LOSE, Outcome.PENDING])


def test_pending_with_void_cannot_be_settled() -> None:
    bet = _bet(2.0, 3.0, stake=10.0)
    with pytest.raises(ValueError):
        settle_parlay(bet, [Outcome.PENDING, Outcome.VOID])


def test_all_pending_cannot_be_settled() -> None:
    bet = _bet(2.0, 3.0, stake=10.0)
    with pytest.raises(ValueError):
        settle_parlay(bet, [Outcome.PENDING, Outcome.PENDING])


# --- Combinada de 1 perna --------------------------------------------------


def test_single_leg_win_pays_its_odds() -> None:
    bet = _bet(2.5, stake=10.0)
    result = settle_parlay(bet, [Outcome.WIN])
    assert result.status is BetStatus.WIN
    assert result.effective_odds == pytest.approx(2.5)
    assert result.payout == pytest.approx(25.0)
    assert result.profit == pytest.approx(15.0)


def test_single_leg_void_returns_stake() -> None:
    bet = _bet(2.5, stake=10.0)
    result = settle_parlay(bet, [Outcome.VOID])
    assert result.status is BetStatus.VOID
    assert result.effective_odds == pytest.approx(1.0)
    assert result.payout == pytest.approx(10.0)
    assert result.profit == pytest.approx(0.0)


def test_single_leg_lose_loses_stake() -> None:
    bet = _bet(2.5, stake=10.0)
    result = settle_parlay(bet, [Outcome.LOSE])
    assert result.status is BetStatus.LOSE
    assert result.payout == pytest.approx(0.0)
    assert result.profit == pytest.approx(-10.0)


# --- Mistura WIN + VOID ----------------------------------------------------


def test_win_plus_void_pays_only_winning_legs() -> None:
    # 2 VOID saem (viram 1.0); so a perna 3.0 conta.
    bet = _bet(2.0, 3.0, 5.0, stake=10.0)
    result = settle_parlay(bet, [Outcome.VOID, Outcome.WIN, Outcome.VOID])
    assert result.status is BetStatus.WIN
    assert result.effective_odds == pytest.approx(3.0)
    assert result.payout == pytest.approx(30.0)
    assert result.profit == pytest.approx(20.0)


def test_multiple_wins_with_one_void() -> None:
    # 4 pernas: 3 WIN, 1 VOID -> produto das 3 WIN.
    bet = _bet(1.5, 2.0, 4.0, 3.0, stake=10.0)
    result = settle_parlay(bet, [Outcome.WIN, Outcome.VOID, Outcome.WIN, Outcome.WIN])
    assert result.status is BetStatus.WIN
    assert result.effective_odds == pytest.approx(1.5 * 4.0 * 3.0)  # 18.0
    assert result.payout == pytest.approx(180.0)
    assert result.profit == pytest.approx(170.0)


# --- Stake fracionaria -----------------------------------------------------


def test_fractional_stake_win() -> None:
    bet = _bet(1.91, 2.5, stake=2.5)
    result = settle_parlay(bet, [Outcome.WIN, Outcome.WIN])
    assert result.status is BetStatus.WIN
    assert result.effective_odds == pytest.approx(1.91 * 2.5)  # 4.775
    assert result.payout == pytest.approx(2.5 * 1.91 * 2.5)  # 11.9375
    assert result.profit == pytest.approx(2.5 * 1.91 * 2.5 - 2.5)


def test_fractional_stake_void_returns_exact_stake() -> None:
    bet = _bet(2.0, 3.0, stake=0.37)
    result = settle_parlay(bet, [Outcome.VOID, Outcome.VOID])
    assert result.status is BetStatus.VOID
    assert result.payout == pytest.approx(0.37)
    assert result.profit == pytest.approx(0.0)


# --- Combinada longa -------------------------------------------------------


def test_long_parlay_all_win() -> None:
    odds = (1.2, 1.5, 2.0, 1.8, 3.0, 1.4, 2.5)  # 7 pernas
    bet = _bet(*odds, stake=10.0)
    result = settle_parlay(bet, [Outcome.WIN] * 7)
    from math import prod

    expected = prod(odds)
    assert result.status is BetStatus.WIN
    assert result.effective_odds == pytest.approx(expected)
    assert result.payout == pytest.approx(10.0 * expected)
    assert result.profit == pytest.approx(10.0 * expected - 10.0)


def test_long_parlay_one_lose_kills_everything() -> None:
    odds = (1.2, 1.5, 2.0, 1.8, 3.0, 1.4, 2.5, 1.9)  # 8 pernas
    outcomes = [Outcome.WIN] * 8
    outcomes[5] = Outcome.LOSE  # uma perda no meio
    bet = _bet(*odds, stake=10.0)
    result = settle_parlay(bet, outcomes)
    assert result.status is BetStatus.LOSE
    assert result.payout == pytest.approx(0.0)
    assert result.profit == pytest.approx(-10.0)


def test_long_parlay_mixed_wins_and_voids() -> None:
    odds = (2.0, 3.0, 1.5, 4.0, 2.5, 1.8)  # 6 pernas
    outcomes = [
        Outcome.WIN,
        Outcome.VOID,
        Outcome.WIN,
        Outcome.VOID,
        Outcome.WIN,
        Outcome.WIN,
    ]
    bet = _bet(*odds, stake=10.0)
    result = settle_parlay(bet, outcomes)
    from math import prod

    expected = prod([2.0, 1.5, 2.5, 1.8])  # so as WIN
    assert result.status is BetStatus.WIN
    assert result.effective_odds == pytest.approx(expected)
    assert result.payout == pytest.approx(10.0 * expected)


# --- Odds altas (precisao float) -------------------------------------------


def test_high_odds_long_shot_win() -> None:
    bet = _bet(50.0, 25.0, stake=1.0)
    result = settle_parlay(bet, [Outcome.WIN, Outcome.WIN])
    assert result.status is BetStatus.WIN
    assert result.effective_odds == pytest.approx(1250.0)
    assert result.payout == pytest.approx(1250.0)
    assert result.profit == pytest.approx(1249.0)


# --- Contagem de resultados (boundary) -------------------------------------


def test_too_many_outcomes_raises() -> None:
    bet = _bet(2.0, 3.0)
    with pytest.raises(ValueError):
        settle_parlay(bet, [Outcome.WIN, Outcome.WIN, Outcome.WIN])


def test_empty_outcomes_against_one_leg_raises() -> None:
    bet = _bet(2.0)
    with pytest.raises(ValueError):
        settle_parlay(bet, [])
