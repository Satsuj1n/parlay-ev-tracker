"""Testes do motor de EV (funcoes puras de probabilidade e margem)."""

import pytest

from parlay_ev_tracker.core.ev import (
    combined_odds,
    exact_theoretical_return_per_unit,
    implied_probability,
    overround,
    theoretical_ev_per_unit,
    theoretical_return_per_unit,
)

pytestmark = pytest.mark.unit


class TestImpliedProbability:
    def test_even_odds_is_half(self) -> None:
        assert implied_probability(2.0) == pytest.approx(0.5)

    def test_higher_odds_lower_probability(self) -> None:
        assert implied_probability(4.0) == pytest.approx(0.25)

    def test_rejects_odds_at_or_below_one(self) -> None:
        with pytest.raises(ValueError):
            implied_probability(1.0)


class TestCombinedOdds:
    def test_multiplies_two_legs(self) -> None:
        assert combined_odds([2.0, 3.0]) == pytest.approx(6.0)

    def test_multiplies_three_legs(self) -> None:
        assert combined_odds([1.5, 2.0, 2.0]) == pytest.approx(6.0)

    def test_empty_raises(self) -> None:
        with pytest.raises(ValueError):
            combined_odds([])


class TestOverround:
    def test_fair_market_has_no_margin(self) -> None:
        # mercado justo: prob implicitas somam 1.0 -> 0% de margem
        assert overround([2.0, 2.0]) == pytest.approx(0.0)

    def test_typical_market_has_positive_margin(self) -> None:
        # mercado 1.91 / 1.91 ~ 4.7% de margem da casa
        assert overround([1.91, 1.91]) == pytest.approx(0.0471, abs=1e-3)


class TestTheoreticalEv:
    def test_no_margin_single_leg_is_fair(self) -> None:
        # sem margem, aposta justa: volta exatamente R$1 por R$1
        assert theoretical_return_per_unit(1, 0.0) == pytest.approx(1.0)

    def test_no_margin_any_number_of_legs_is_fair(self) -> None:
        assert theoretical_return_per_unit(8, 0.0) == pytest.approx(1.0)

    def test_single_leg_with_margin(self) -> None:
        assert theoretical_return_per_unit(1, 0.05) == pytest.approx(1 / 1.05)

    def test_margin_compounds_across_legs(self) -> None:
        # o cerne da tese: a margem vira (1+m)^N
        assert theoretical_return_per_unit(10, 0.05) == pytest.approx(1 / 1.05**10)
        assert theoretical_return_per_unit(10, 0.07) == pytest.approx(1 / 1.07**10)

    def test_more_legs_means_worse_return(self) -> None:
        # combinada mais longa -> retorno esperado menor (margem composta)
        r2 = theoretical_return_per_unit(2, 0.05)
        r10 = theoretical_return_per_unit(10, 0.05)
        assert r10 < r2 < 1.0

    def test_ev_is_return_minus_one_and_negative(self) -> None:
        assert theoretical_ev_per_unit(10, 0.05) == pytest.approx(1 / 1.05**10 - 1)
        assert theoretical_ev_per_unit(10, 0.05) < 0

    def test_rejects_zero_legs(self) -> None:
        with pytest.raises(ValueError):
            theoretical_return_per_unit(0, 0.05)

    def test_rejects_negative_margin(self) -> None:
        with pytest.raises(ValueError):
            theoretical_return_per_unit(3, -0.01)


class TestExactTheoreticalReturn:
    """EV teorico EXATO: margem (overround) REAL por perna, nao uma assumida.

    Generaliza theoretical_return_per_unit: 1 / prod(1 + m_i).
    """

    def test_single_leg_equals_one_over_one_plus_margin(self) -> None:
        assert exact_theoretical_return_per_unit([0.05]) == pytest.approx(1 / 1.05)

    def test_multiplies_per_leg_margins(self) -> None:
        # margens diferentes por perna compoem: 1 / ((1+0.05)(1+0.08))
        assert exact_theoretical_return_per_unit([0.05, 0.08]) == pytest.approx(1 / (1.05 * 1.08))

    def test_matches_assumed_margin_when_all_equal(self) -> None:
        # consistencia: margens iguais reproduzem 1/(1+m)^N (a versao assumida)
        m, n = 0.05, 4
        assert exact_theoretical_return_per_unit([m] * n) == pytest.approx(
            theoretical_return_per_unit(n, m)
        )

    def test_zero_margin_is_fair(self) -> None:
        assert exact_theoretical_return_per_unit([0.0, 0.0]) == pytest.approx(1.0)

    def test_from_real_market_odds(self) -> None:
        # overround real de um mercado 2-vias [1.91, 1.91] alimenta o EV exato
        m = overround([1.91, 1.91])
        assert exact_theoretical_return_per_unit([m, m]) == pytest.approx(1 / (1 + m) ** 2)

    def test_empty_raises(self) -> None:
        with pytest.raises(ValueError):
            exact_theoretical_return_per_unit([])

    @pytest.mark.parametrize("bad", [float("nan"), float("inf")])
    def test_non_finite_overround_raises(self, bad: float) -> None:
        with pytest.raises(ValueError):
            exact_theoretical_return_per_unit([0.05, bad])

    def test_factor_at_or_below_zero_raises(self) -> None:
        # 1 + m <= 0 quebra a matematica (divisao por zero / sinal invertido)
        with pytest.raises(ValueError):
            exact_theoretical_return_per_unit([-1.0])
