"""Especificacao (via testes) da simulacao de staking strategy-driven.

Liquida de ponta a ponta (via settle_parlay) para exercitar o fluxo real
Bet -> BetResult -> simulate, espelhando test_report.py.
"""

from collections.abc import Sequence
from datetime import datetime

import pytest

from parlay_ev_tracker.core.ev import combined_odds, implied_probability, overround
from parlay_ev_tracker.core.settlement import settle_parlay
from parlay_ev_tracker.core.staking import (
    FlatStake,
    KellyStake,
    PercentStake,
    simulate,
)
from parlay_ev_tracker.domain.models import Bet, Leg, Outcome, SettledBet

pytestmark = pytest.mark.unit


def _settled(odds: Sequence[float], outcomes: Sequence[Outcome], stake: float = 10.0) -> SettledBet:
    """Monta uma combinada e ja a liquida (exercita settle_parlay)."""
    legs = tuple(Leg(market="m", selection="s", odds=o) for o in odds)
    bet = Bet(legs=legs, stake=stake, placed_at=datetime(2026, 6, 5))
    return SettledBet(bet=bet, result=settle_parlay(bet, list(outcomes)))


def _settled_mo(
    legs_data: Sequence[tuple[float, tuple[float, ...]]],
    outcomes: Sequence[Outcome],
    stake: float = 10.0,
) -> SettledBet:
    """Como _settled, mas cada perna leva (odds, market_odds) -- liquida real."""
    legs = tuple(Leg(market="m", selection="s", odds=o, market_odds=mo) for o, mo in legs_data)
    bet = Bet(legs=legs, stake=stake, placed_at=datetime(2026, 6, 5))
    return SettledBet(bet=bet, result=settle_parlay(bet, list(outcomes)))


class TestFlatStake:
    def test_known_sequence_exact_values(self) -> None:
        # flat 10: WIN (odd 2.0 -> +10), LOSE (-10), WIN (odd 3.0 -> +20)
        settled = [
            _settled([2.0], [Outcome.WIN], stake=10.0),  # +10
            _settled([2.0], [Outcome.LOSE], stake=10.0),  # -10
            _settled([3.0], [Outcome.WIN], stake=10.0),  # +20
        ]
        curve = simulate(settled, starting=100.0, strategy=FlatStake(10.0))
        assert curve == pytest.approx([100.0, 110.0, 100.0, 120.0])

    def test_amount_capped_by_bankroll(self) -> None:
        # amount maior que a banca -> aposta so o que tem (min(amount, bankroll))
        settled = [_settled([2.0], [Outcome.WIN], stake=10.0)]  # WIN odd 2.0
        curve = simulate(settled, starting=30.0, strategy=FlatStake(100.0))
        # stake = min(100, 30) = 30; WIN -> +30 * (2-1) = +30
        assert curve == pytest.approx([30.0, 60.0])

    def test_non_positive_amount_raises(self) -> None:
        with pytest.raises(ValueError):
            FlatStake(0.0)
        with pytest.raises(ValueError):
            FlatStake(-5.0)


class TestPercentStake:
    def test_proportional_to_bankroll(self) -> None:
        # 10% da banca corrente, recomposta a cada rodada
        settled = [
            _settled([2.0], [Outcome.WIN], stake=10.0),  # stake 100, +100 -> 1100
            _settled([2.0], [Outcome.LOSE], stake=10.0),  # stake 110, -110 -> 990
        ]
        curve = simulate(settled, starting=1000.0, strategy=PercentStake(0.10))
        assert curve == pytest.approx([1000.0, 1100.0, 990.0])

    def test_fraction_out_of_range_raises(self) -> None:
        for bad in (0.0, -0.1, 1.5):
            with pytest.raises(ValueError):
                PercentStake(bad)

    def test_fraction_one_is_allowed(self) -> None:
        # fronteira: fraction == 1.0 e valido (aposta a banca inteira)
        settled = [_settled([2.0], [Outcome.WIN], stake=10.0)]
        curve = simulate(settled, starting=50.0, strategy=PercentStake(1.0))
        assert curve == pytest.approx([50.0, 100.0])  # +50 * (2-1)


class TestKellyStake:
    def test_negative_ev_parlay_stakes_near_zero(self) -> None:
        # combinada -EV (sem market_odds, p implicita = 1/combined): f_star ~ 0,
        # banca quase parada. p = 1/6, b = 5 -> f_star = (5/6 - 5/6)/5 = 0.
        settled = [
            _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0),
            _settled([2.0, 3.0], [Outcome.LOSE, Outcome.WIN], stake=10.0),
        ]
        curve = simulate(settled, starting=1000.0, strategy=KellyStake(1.0))
        # f_star exatamente 0 com p implicita -> banca nao muda
        assert curve == pytest.approx([1000.0, 1000.0, 1000.0])

    def test_dvigs_when_market_odds_present(self) -> None:
        # Caminho de-vig: com market_odds, p NAO e a implicita 1/o -- e a justa
        # (1/o)/(1+m). Num mercado ASSIMETRICO o p de-vigado difere do que o
        # caminho implicito (sem market_odds) produziria. Aqui travamos que o
        # modulo usa de-vig: stake bate a formula de-vigada, nao a implicita.
        # (Aposta segue 0: de-vig num mercado real e -EV por construcao -- a tese.)
        leg_data = [(2.10, (2.10, 1.80))]
        settled = [_settled_mo(leg_data, [Outcome.WIN])]

        # f_star de-vigado esperado (replicando a formula do modulo)
        m = overround([2.10, 1.80])
        p_devig = implied_probability(2.10) / (1.0 + m)
        b = combined_odds([2.10]) - 1.0
        f_star_devig = (b * p_devig - (1.0 - p_devig)) / b
        # f_star da via de-vigada == (1/(1+m) - 1)/b: negativo, especifico do mercado
        assert f_star_devig == pytest.approx((1.0 / (1.0 + m) - 1.0) / b)
        assert f_star_devig < 0.0  # de-vig confirma -EV -> Kelly nao aposta

        # implicita (se NAO houvesse market_odds) daria exatamente 0, nao isto:
        p_implied = implied_probability(2.10)
        f_star_implied = (b * p_implied - (1.0 - p_implied)) / b
        assert f_star_implied == pytest.approx(0.0)
        assert f_star_devig != pytest.approx(f_star_implied)  # caminhos divergem

        curve = simulate(settled, starting=1000.0, strategy=KellyStake(1.0))
        assert curve == pytest.approx([1000.0, 1000.0])  # stake 0 -> banca parada

    def test_stakes_zero_for_valid_parlay_regardless_of_fraction(self) -> None:
        # Verdade do dominio: market_odds exige overround >= 0 (guard do Leg),
        # entao f_star <= 0 SEMPRE -> Kelly aposta 0 em QUALQUER combinada valida,
        # para qualquer fraction. Banca parada. (A tese: Kelly nunca aposta combo.)
        settled = [_settled_mo([(2.10, (2.10, 1.80))], [Outcome.WIN])]
        for frac in (0.1, 0.5, 1.0):
            curve = simulate(settled, starting=1000.0, strategy=KellyStake(frac))
            assert curve == pytest.approx([1000.0, 1000.0])

    def test_stake_for_is_exactly_zero_both_paths(self) -> None:
        # observa o stake DIRETO (nao so a curva): implicita e de-vigada -> 0.0,
        # travando o clamp. Substitui o antigo teste que fingia +EV via stub.
        implicit = _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN])
        devig = _settled_mo([(2.10, (2.10, 1.80))], [Outcome.WIN])
        assert KellyStake(1.0).stake_for(1000.0, implicit) == pytest.approx(0.0)
        assert KellyStake(1.0).stake_for(1000.0, devig) == pytest.approx(0.0)

    def test_implied_path_zero_stake_without_market_odds(self) -> None:
        # Sem market_odds: p = 1/combined -> f_star == 0 (EV exatamente neutro
        # na prob implicita) -> Kelly aposta 0, banca parada.
        settled = [_settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN], stake=10.0)]
        curve = simulate(settled, starting=1000.0, strategy=KellyStake(1.0))
        assert curve == pytest.approx([1000.0, 1000.0])

    def test_fraction_out_of_range_raises(self) -> None:
        for bad in (0.0, -0.2, 2.0):
            with pytest.raises(ValueError):
                KellyStake(bad)


class TestSimulateMechanics:
    def test_void_does_not_change_bankroll(self) -> None:
        settled = [_settled([2.0, 3.0], [Outcome.VOID, Outcome.VOID], stake=10.0)]
        curve = simulate(settled, starting=500.0, strategy=FlatStake(50.0))
        assert curve == pytest.approx([500.0, 500.0])

    def test_bankroll_breaks_clamps_to_zero(self) -> None:
        # banca quebra na 1a perda; pontos restantes ficam 0.0
        settled = [
            _settled([2.0], [Outcome.LOSE], stake=10.0),  # aposta tudo e perde -> 0
            _settled([2.0], [Outcome.WIN], stake=10.0),  # nao da pra apostar -> 0
            _settled([2.0], [Outcome.WIN], stake=10.0),  # idem -> 0
        ]
        curve = simulate(settled, starting=100.0, strategy=PercentStake(1.0))
        assert curve == pytest.approx([100.0, 0.0, 0.0, 0.0])

    def test_curve_length_is_settled_plus_one(self) -> None:
        settled = [_settled([2.0], [Outcome.WIN], stake=10.0) for _ in range(20)]
        curve = simulate(settled, starting=1000.0, strategy=FlatStake(10.0))
        assert len(curve) == len(settled) + 1

    def test_empty_curve_returns_only_starting(self) -> None:
        assert simulate([], starting=1000.0, strategy=FlatStake(10.0)) == pytest.approx([1000.0])

    @pytest.mark.parametrize("starting", [0.0, -50.0])
    def test_non_positive_starting_raises(self, starting: float) -> None:
        with pytest.raises(ValueError):
            simulate([_settled([2.0], [Outcome.WIN])], starting=starting, strategy=FlatStake(10.0))

    def test_win_uses_recorded_effective_odds_with_partial_void(self) -> None:
        # WIN+VOID: effective_odds = 2.0 (perna void vira 1.0), nao 2.0*3.0.
        # simulate aplica o resultado RECORDADO, sem re-liquidar.
        settled = [_settled([2.0, 3.0], [Outcome.WIN, Outcome.VOID], stake=10.0)]
        curve = simulate(settled, starting=1000.0, strategy=FlatStake(100.0))
        # +100 * (2.0 - 1) = +100
        assert curve == pytest.approx([1000.0, 1100.0])
