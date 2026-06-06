"""Testes do motor de EV (funcoes puras de probabilidade e margem)."""

import pytest

from parlay_ev_tracker.core.ev import (
    combined_odds,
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
