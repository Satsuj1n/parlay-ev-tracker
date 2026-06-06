"""Especificacao (via testes) do motor de relatorio de EV realizado.

Em RED ate core/report.py existir. Os helpers liquidam de ponta a ponta
(via settle_parlay) para exercitar o fluxo real Bet -> BetResult -> report.
"""

from collections.abc import Sequence
from datetime import datetime

import pytest

from parlay_ev_tracker.core.report import bankroll_curve, build_ev_report
from parlay_ev_tracker.core.settlement import settle_parlay
from parlay_ev_tracker.domain.models import Bet, Leg, Outcome, SettledBet

pytestmark = pytest.mark.unit


def _settled(odds: Sequence[float], outcomes: Sequence[Outcome], stake: float = 10.0) -> SettledBet:
    """Monta uma combinada e ja a liquida (exercita settle_parlay)."""
    legs = tuple(Leg(market="m", selection="s", odds=o) for o in odds)
    bet = Bet(legs=legs, stake=stake, placed_at=datetime(2026, 6, 5))
    return SettledBet(bet=bet, result=settle_parlay(bet, list(outcomes)))


class TestBuildEvReport:
    def test_empty_raises(self) -> None:
        with pytest.raises(ValueError):
            build_ev_report([])

    def test_single_winning_bet(self) -> None:
        settled = [_settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0)]
        r = build_ev_report(settled)
        assert r.n_bets == 1
        assert r.n_won == 1
        assert r.total_staked == pytest.approx(10.0)
        assert r.total_returned == pytest.approx(60.0)
        assert r.net_profit == pytest.approx(50.0)
        assert r.roi == pytest.approx(5.0)
        assert r.hit_rate == pytest.approx(1.0)
        assert r.avg_implied_win_prob == pytest.approx(1 / 6)
        assert r.realized_return_per_unit == pytest.approx(6.0)

    def test_single_losing_bet(self) -> None:
        settled = [_settled([2.0, 2.0], [Outcome.WIN, Outcome.LOSE], stake=10.0)]
        r = build_ev_report(settled)
        assert r.n_won == 0
        assert r.n_lost == 1
        assert r.net_profit == pytest.approx(-10.0)
        assert r.roi == pytest.approx(-1.0)
        assert r.realized_return_per_unit == pytest.approx(0.0)

    def test_void_bet_returns_stake(self) -> None:
        settled = [_settled([2.0, 3.0], [Outcome.VOID, Outcome.VOID], stake=10.0)]
        r = build_ev_report(settled)
        assert r.n_void == 1
        assert r.n_won == 0
        assert r.net_profit == pytest.approx(0.0)
        assert r.realized_return_per_unit == pytest.approx(1.0)

    def test_mixed_win_and_loss(self) -> None:
        settled = [
            _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0),  # +50
            _settled([2.0, 2.0], [Outcome.WIN, Outcome.LOSE], stake=10.0),  # -10
        ]
        r = build_ev_report(settled)
        assert r.n_bets == 2
        assert r.n_won == 1
        assert r.n_lost == 1
        assert r.total_staked == pytest.approx(20.0)
        assert r.total_returned == pytest.approx(60.0)
        assert r.net_profit == pytest.approx(40.0)
        assert r.roi == pytest.approx(2.0)
        assert r.hit_rate == pytest.approx(0.5)
        assert r.realized_return_per_unit == pytest.approx(3.0)


class TestBankrollCurve:
    def test_curve_tracks_cumulative_profit(self) -> None:
        settled = [
            _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0),  # +50
            _settled([2.0, 2.0], [Outcome.WIN, Outcome.LOSE], stake=10.0),  # -10
            _settled([2.0, 3.0], [Outcome.VOID, Outcome.VOID], stake=10.0),  # 0
        ]
        curve = bankroll_curve(settled, starting=1000.0)
        assert curve == pytest.approx([1000.0, 1050.0, 1040.0, 1040.0])

    def test_non_positive_starting_raises(self) -> None:
        with pytest.raises(ValueError):
            bankroll_curve([], starting=0.0)


# --- Edge cases adicionais (auditoria adversarial) -------------------------
#
# Funcoes standalone module-level. Travam invariantes financeiras e a
# semantica ATUAL de VOID nas metricas (questionada pela auditoria -> ver
# design notes). Todos verificados contra a implementacao atual.


def test_partial_void_uses_placed_odds_not_effective() -> None:
    # WIN+VOID: payout usa effective_odds (void->1.0 => 2.0x), mas
    # avg_implied_win_prob usa as odds APOSTADAS (2.0*3.0=6.0 => 1/6).
    # Esse descasamento e proposital e e a tese do produto -- travamos aqui.
    settled = [_settled([2.0, 3.0], [Outcome.WIN, Outcome.VOID], stake=10.0)]
    r = build_ev_report(settled)
    assert r.n_won == 1
    assert r.n_void == 0
    assert r.total_returned == pytest.approx(20.0)  # stake * 2.0 (perna void vira 1.0)
    assert r.net_profit == pytest.approx(10.0)
    assert r.realized_return_per_unit == pytest.approx(2.0)
    # implied usa TODAS as odds apostadas (2.0*3.0), nao a effective pos-void
    assert r.avg_implied_win_prob == pytest.approx(1 / 6)


def test_all_void_report_breaks_even() -> None:
    settled = [
        _settled([2.0, 3.0], [Outcome.VOID, Outcome.VOID], stake=10.0),
        _settled([1.5, 4.0], [Outcome.VOID, Outcome.VOID], stake=25.0),
    ]
    r = build_ev_report(settled)
    assert r.n_void == 2
    assert r.n_won == 0
    assert r.n_lost == 0
    assert r.total_staked == pytest.approx(35.0)
    assert r.total_returned == pytest.approx(35.0)
    assert r.net_profit == pytest.approx(0.0)
    assert r.roi == pytest.approx(0.0)
    assert r.hit_rate == pytest.approx(0.0)
    assert r.realized_return_per_unit == pytest.approx(1.0)


def test_multiple_losses_drain_to_minus_one_roi() -> None:
    settled = [
        _settled([5.0, 6.0], [Outcome.WIN, Outcome.LOSE], stake=10.0),
        _settled([3.0, 4.0], [Outcome.LOSE, Outcome.WIN], stake=20.0),
        _settled([2.0, 8.0], [Outcome.LOSE, Outcome.LOSE], stake=5.0),
    ]
    r = build_ev_report(settled)
    assert r.n_lost == 3
    assert r.n_won == 0
    assert r.total_returned == pytest.approx(0.0)
    assert r.net_profit == pytest.approx(-35.0)
    assert r.roi == pytest.approx(-1.0)
    assert r.realized_return_per_unit == pytest.approx(0.0)
    assert r.hit_rate == pytest.approx(0.0)


def test_win_lose_void_counters_are_independent() -> None:
    settled = [
        _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0),  # WIN  payout 60
        _settled([2.0, 2.0], [Outcome.WIN, Outcome.LOSE], stake=10.0),  # LOSE payout 0
        _settled([2.0, 3.0], [Outcome.VOID, Outcome.VOID], stake=10.0),  # VOID payout 10
    ]
    r = build_ev_report(settled)
    assert r.n_bets == 3
    assert (r.n_won, r.n_lost, r.n_void) == (1, 1, 1)
    assert r.hit_rate == pytest.approx(1 / 3)  # semantica ATUAL: VOID no denominador
    assert r.total_staked == pytest.approx(30.0)
    assert r.total_returned == pytest.approx(70.0)
    assert r.net_profit == pytest.approx(40.0)


def test_aggregates_weight_by_stake() -> None:
    settled = [
        _settled([2.0], [Outcome.WIN], stake=100.0),  # payout 200, +100
        _settled([2.0], [Outcome.LOSE], stake=10.0),  # payout 0,  -10
    ]
    r = build_ev_report(settled)
    assert r.total_staked == pytest.approx(110.0)
    assert r.total_returned == pytest.approx(200.0)
    assert r.net_profit == pytest.approx(90.0)
    assert r.roi == pytest.approx(90.0 / 110.0)
    assert r.realized_return_per_unit == pytest.approx(200.0 / 110.0)


def test_avg_implied_prob_is_mean_across_bets() -> None:
    settled = [
        _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0),  # 1/6
        _settled([2.0, 2.0], [Outcome.WIN, Outcome.WIN], stake=10.0),  # 1/4
    ]
    r = build_ev_report(settled)
    assert r.avg_implied_win_prob == pytest.approx((1 / 6 + 1 / 4) / 2)


def test_void_does_not_count_as_win_but_dilutes_hit_rate() -> None:
    # Documenta a semantica ATUAL (questionada pela auditoria): o VOID entra
    # no denominador do hit_rate (dilui) E no numerador do avg_implied (com a
    # odd apostada cheia). Ambas as metricas incluem o VOID -- trava isso.
    settled = [
        _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0),  # WIN, 1/6
        _settled([2.0, 2.0], [Outcome.VOID, Outcome.VOID], stake=10.0),  # VOID, 1/4
    ]
    r = build_ev_report(settled)
    assert r.n_bets == 2
    assert r.n_won == 1
    assert r.n_void == 1
    assert r.hit_rate == pytest.approx(1 / 2)  # VOID dilui o denominador
    assert r.avg_implied_win_prob == pytest.approx((1 / 6 + 1 / 4) / 2)


def test_realized_return_per_unit_equals_roi_plus_one() -> None:
    settled = [
        _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0),
        _settled([2.0, 2.0], [Outcome.WIN, Outcome.LOSE], stake=15.0),
        _settled([2.0, 3.0], [Outcome.VOID, Outcome.VOID], stake=20.0),
    ]
    r = build_ev_report(settled)
    assert r.realized_return_per_unit == pytest.approx(r.roi + 1.0)


def test_empty_curve_returns_only_starting() -> None:
    assert bankroll_curve([], starting=1000.0) == pytest.approx([1000.0])


@pytest.mark.parametrize("starting", [0.0, -50.0])
def test_non_positive_starting_raises_for_zero_and_negative(starting: float) -> None:
    with pytest.raises(ValueError):
        bankroll_curve([_settled([2.0], [Outcome.WIN])], starting=starting)


def test_curve_length_is_settled_plus_one() -> None:
    settled = [_settled([2.0], [Outcome.WIN], stake=10.0) for _ in range(50)]
    r = build_ev_report(settled)
    assert r.n_bets == 50
    assert r.n_won == 50
    curve = bankroll_curve(settled, starting=1000.0)
    assert len(curve) == len(settled) + 1
    assert curve[-1] == pytest.approx(1000.0 + 50 * 10.0)


def test_curve_endpoint_equals_starting_plus_net_profit() -> None:
    settled = [
        _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0),
        _settled([2.0, 2.0], [Outcome.WIN, Outcome.LOSE], stake=10.0),
        _settled([2.0, 3.0], [Outcome.VOID, Outcome.VOID], stake=10.0),
    ]
    r = build_ev_report(settled)
    curve = bankroll_curve(settled, starting=1000.0)
    assert curve[-1] == pytest.approx(1000.0 + r.net_profit)


# --- EV teorico a-priori (margem composta) ---------------------------------


def test_report_includes_theoretical_return() -> None:
    # combinada de 2 pernas, margem assumida 5% -> teorico = 1/1.05^2
    settled = [_settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0)]
    r = build_ev_report(settled, assumed_leg_margin=0.05)
    assert r.assumed_leg_margin == pytest.approx(0.05)
    assert r.avg_theoretical_return_per_unit == pytest.approx(1 / 1.05**2)


def test_default_assumed_margin_is_five_percent() -> None:
    settled = [_settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0)]
    r = build_ev_report(settled)  # sem passar margem
    assert r.assumed_leg_margin == pytest.approx(0.05)


def test_theoretical_averages_across_leg_counts() -> None:
    # media do 1/(1+m)^N entre uma combinada de 2 e uma de 3 pernas
    settled = [
        _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0),
        _settled([2.0, 2.0, 2.0], [Outcome.WIN, Outcome.WIN, Outcome.WIN], stake=10.0),
    ]
    r = build_ev_report(settled, assumed_leg_margin=0.05)
    expected = (1 / 1.05**2 + 1 / 1.05**3) / 2
    assert r.avg_theoretical_return_per_unit == pytest.approx(expected)


def test_theoretical_return_below_one_proves_negative_ev() -> None:
    # qualquer combinada com margem > 0 tem retorno teorico < 1 (EV negativo)
    settled = [_settled([2.0] * 5, [Outcome.WIN] * 5, stake=10.0)]
    r = build_ev_report(settled, assumed_leg_margin=0.05)
    assert r.avg_theoretical_return_per_unit < 1.0
