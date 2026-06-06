"""Especificacao (via testes) do motor de relatorio de EV realizado.

Em RED ate core/report.py existir. Os helpers liquidam de ponta a ponta
(via settle_parlay) para exercitar o fluxo real Bet -> BetResult -> report.
"""

from collections.abc import Sequence
from datetime import datetime

import pytest

from parlay_ev_tracker.core.ev import exact_theoretical_return_per_unit, overround
from parlay_ev_tracker.core.report import (
    MIN_DECIDED_FOR_SIGNIFICANCE,
    bankroll_curve,
    build_ev_report,
)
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
    assert r.n_decided == 2  # WIN + LOSE; VOID fora da base
    assert r.hit_rate == pytest.approx(1 / 2)  # semantica NOVA: 1 ganha / 2 decididas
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


def test_void_excluded_from_hit_rate_and_implied() -> None:
    # Semantica NOVA (TODO #2): VOID sai do hit_rate E do avg_implied -- so
    # combinadas DECIDIDAS (WIN/LOSE) contam; n_decided expoe a base real.
    settled = [
        _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0),  # WIN decidida, 1/6
        _settled([2.0, 2.0], [Outcome.VOID, Outcome.VOID], stake=10.0),  # VOID, fora
    ]
    r = build_ev_report(settled)
    assert r.n_bets == 2
    assert r.n_won == 1
    assert r.n_void == 1
    assert r.n_decided == 1  # so a WIN conta como decidida
    assert r.hit_rate == pytest.approx(1.0)  # 1 ganha / 1 decidida (VOID fora)
    assert r.avg_implied_win_prob == pytest.approx(1 / 6)  # so a bet decidida entra


def test_n_decided_is_won_plus_lost() -> None:
    settled = [
        _settled([2.0], [Outcome.WIN], stake=10.0),
        _settled([2.0], [Outcome.LOSE], stake=10.0),
        _settled([2.0], [Outcome.VOID], stake=10.0),
        _settled([2.0], [Outcome.VOID], stake=10.0),
    ]
    r = build_ev_report(settled)
    assert (r.n_won, r.n_lost, r.n_void) == (1, 1, 2)
    assert r.n_decided == 2
    assert r.hit_rate == pytest.approx(1 / 2)


def test_all_void_has_zero_decided_and_safe_metrics() -> None:
    # nenhuma decidida -> sem divisao por zero; hit_rate e implied caem a 0.0
    settled = [
        _settled([2.0, 3.0], [Outcome.VOID, Outcome.VOID], stake=10.0),
        _settled([1.5, 4.0], [Outcome.VOID, Outcome.VOID], stake=25.0),
    ]
    r = build_ev_report(settled)
    assert r.n_decided == 0
    assert r.hit_rate == pytest.approx(0.0)
    assert r.avg_implied_win_prob == pytest.approx(0.0)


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


# --- EV teorico EXATO (overround real por perna, via market_odds) -----------


def _settled_mo(
    legs_data: Sequence[tuple[float, tuple[float, ...]]],
    outcomes: Sequence[Outcome],
    stake: float = 10.0,
) -> SettledBet:
    """Como _settled, mas cada perna leva (odds, market_odds) -- liquida real."""
    legs = tuple(Leg(market="m", selection="s", odds=o, market_odds=mo) for o, mo in legs_data)
    bet = Bet(legs=legs, stake=stake, placed_at=datetime(2026, 6, 5))
    return SettledBet(bet=bet, result=settle_parlay(bet, list(outcomes)))


class TestExactTheoreticalReport:
    def test_none_when_no_market_odds(self) -> None:
        # CSV antigo (sem market_odds): metrica exata indisponivel, nao quebra
        settled = [_settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN])]
        r = build_ev_report(settled)
        assert r.avg_exact_theoretical_return_per_unit is None
        assert r.n_with_market_odds == 0

    def test_computes_exact_when_all_legs_have_market_odds(self) -> None:
        settled = [
            _settled_mo(
                [(1.91, (1.91, 1.91)), (1.91, (1.91, 1.91))],
                [Outcome.WIN, Outcome.WIN],
            )
        ]
        r = build_ev_report(settled)
        m = overround([1.91, 1.91])
        assert r.n_with_market_odds == 1
        assert r.avg_exact_theoretical_return_per_unit == pytest.approx(1 / (1 + m) ** 2)

    def test_bet_excluded_if_any_leg_lacks_market_odds(self) -> None:
        # cobertura parcial (1 perna sem market_odds) -> bet inteira fora do exato
        settled = [
            _settled_mo(
                [(1.91, (1.91, 1.91)), (2.0, ())],
                [Outcome.WIN, Outcome.WIN],
            )
        ]
        r = build_ev_report(settled)
        assert r.avg_exact_theoretical_return_per_unit is None
        assert r.n_with_market_odds == 0

    def test_averages_only_over_qualifying_bets(self) -> None:
        settled = [
            _settled_mo([(1.91, (1.91, 1.91))], [Outcome.WIN]),  # qualifica
            _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN]),  # nao qualifica
        ]
        r = build_ev_report(settled)
        m = overround([1.91, 1.91])
        assert r.n_with_market_odds == 1
        assert r.avg_exact_theoretical_return_per_unit == pytest.approx(1 / (1 + m))

    def test_exact_proves_negative_ev_below_one(self) -> None:
        settled = [_settled_mo([(1.91, (1.91, 1.91))] * 3, [Outcome.WIN] * 3)]
        r = build_ev_report(settled)
        assert r.avg_exact_theoretical_return_per_unit is not None
        assert r.avg_exact_theoretical_return_per_unit < 1.0

    def test_avg_exact_is_mean_across_qualifying_bets(self) -> None:
        # 2 qualificadas com overrounds DIFERENTES + 1 sem market_odds:
        # trava a media (e1+e2)/2 E o divisor (n_with_market_odds, nao n_bets)
        settled = [
            _settled_mo([(1.91, (1.91, 1.91))], [Outcome.WIN]),
            _settled_mo([(1.80, (1.80, 2.05))], [Outcome.WIN]),
            _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN]),  # sem market_odds
        ]
        r = build_ev_report(settled)
        e1 = exact_theoretical_return_per_unit([overround([1.91, 1.91])])
        e2 = exact_theoretical_return_per_unit([overround([1.80, 2.05])])
        assert r.n_with_market_odds == 2
        assert r.avg_exact_theoretical_return_per_unit == pytest.approx((e1 + e2) / 2)

    def test_three_way_market_flows_to_exact(self) -> None:
        # 1X2 (overround assimetrico) chega ao caminho de agregacao exata
        settled = [_settled_mo([(2.5, (2.5, 3.2, 2.9))], [Outcome.WIN])]
        r = build_ev_report(settled)
        assert r.avg_exact_theoretical_return_per_unit == pytest.approx(
            1 / (1 + overround([2.5, 3.2, 2.9]))
        )

    def test_exact_uses_apriori_overround_ignoring_void_outcome(self) -> None:
        # a-priori: medido na hora da aposta -> perna VOID ainda conta no overround
        settled = [
            _settled_mo(
                [(1.91, (1.91, 1.91)), (1.80, (1.80, 2.05))],
                [Outcome.WIN, Outcome.VOID],
            )
        ]
        r = build_ev_report(settled)
        expected = exact_theoretical_return_per_unit(
            [overround([1.91, 1.91]), overround([1.80, 2.05])]
        )
        assert r.n_with_market_odds == 1
        assert r.avg_exact_theoretical_return_per_unit == pytest.approx(expected)

    def test_all_void_with_market_odds_still_qualifies(self) -> None:
        settled = [_settled_mo([(1.91, (1.91, 1.91))], [Outcome.VOID])]
        r = build_ev_report(settled)
        assert r.n_with_market_odds == 1
        assert r.avg_exact_theoretical_return_per_unit is not None


# --- TODO #3: significancia de amostra baseada em n_decided -----------------


def test_sample_not_significant_below_threshold() -> None:
    r = build_ev_report([_settled([2.0], [Outcome.WIN]) for _ in range(5)])
    assert r.n_decided == 5
    assert r.is_sample_significant is False


def test_sample_significant_at_threshold() -> None:
    settled = [_settled([2.0], [Outcome.WIN]) for _ in range(MIN_DECIDED_FOR_SIGNIFICANCE)]
    r = build_ev_report(settled)
    assert r.is_sample_significant is True


def test_significance_uses_decided_not_total_bets() -> None:
    # muitas combinadas, quase todas VOID -> poucas DECIDIDAS -> nao significante
    settled = [_settled([2.0], [Outcome.VOID]) for _ in range(40)]
    settled += [_settled([2.0], [Outcome.WIN]) for _ in range(3)]
    r = build_ev_report(settled)
    assert r.n_bets == 43
    assert r.n_decided == 3
    assert MIN_DECIDED_FOR_SIGNIFICANCE > 3  # premissa do teste
    assert r.is_sample_significant is False


# --- TODO #4: avg_implied_win_prob ponderado por stake ----------------------


def test_weighted_implied_differs_from_equal_with_unequal_stakes() -> None:
    # stakes desiguais -> media ponderada (por R$) != equal-weight (por aposta)
    settled = [
        _settled([2.0], [Outcome.WIN], stake=100.0),  # implied 0.5
        _settled([4.0], [Outcome.WIN], stake=10.0),  # implied 0.25
    ]
    r = build_ev_report(settled)
    equal = (0.5 + 0.25) / 2
    weighted = (100.0 * 0.5 + 10.0 * 0.25) / 110.0
    assert r.avg_implied_win_prob == pytest.approx(equal)
    assert r.avg_implied_win_prob_weighted == pytest.approx(weighted)
    assert r.avg_implied_win_prob_weighted != pytest.approx(equal)


def test_weighted_implied_equals_equal_when_stakes_uniform() -> None:
    settled = [
        _settled([2.0], [Outcome.WIN], stake=10.0),
        _settled([4.0], [Outcome.LOSE], stake=10.0),
    ]
    r = build_ev_report(settled)
    assert r.avg_implied_win_prob_weighted == pytest.approx(r.avg_implied_win_prob)


def test_weighted_implied_excludes_void_stake() -> None:
    # a stake (alta) da VOID nao entra na ponderacao -- so decididas
    settled = [
        _settled([2.0], [Outcome.WIN], stake=10.0),  # implied 0.5
        _settled([4.0], [Outcome.VOID], stake=1000.0),  # fora
    ]
    r = build_ev_report(settled)
    assert r.avg_implied_win_prob_weighted == pytest.approx(0.5)


def test_weighted_implied_zero_when_all_void() -> None:
    settled = [_settled([2.0], [Outcome.VOID], stake=10.0)]
    r = build_ev_report(settled)
    assert r.avg_implied_win_prob_weighted == pytest.approx(0.0)


def test_weighted_implied_combines_void_and_unequal_decided() -> None:
    # combina #2 e #4: VOID de stake ALTA nao polui nem numerador nem divisor,
    # e a ponderacao das 2 decididas desiguais segue correta (divisor = 100+10)
    settled = [
        _settled([2.0], [Outcome.WIN], stake=100.0),  # implied 0.5
        _settled([4.0], [Outcome.LOSE], stake=10.0),  # implied 0.25
        _settled([3.0], [Outcome.VOID], stake=1000.0),  # fora, apesar do stake alto
    ]
    r = build_ev_report(settled)
    assert r.n_decided == 2
    assert r.avg_implied_win_prob_weighted == pytest.approx((100 * 0.5 + 10 * 0.25) / 110)


def test_significance_boundary_just_below_threshold() -> None:
    # fronteira estrita do >=: MIN-1 decididas ainda NAO e significante
    settled = [_settled([2.0], [Outcome.WIN]) for _ in range(MIN_DECIDED_FOR_SIGNIFICANCE - 1)]
    r = build_ev_report(settled)
    assert r.n_decided == MIN_DECIDED_FOR_SIGNIFICANCE - 1
    assert r.is_sample_significant is False
