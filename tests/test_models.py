"""Testes de validacao dos modelos de dominio.

Foco: a extensao Leg.market_odds (odds de TODAS as vias do mercado, usadas
para medir o overround REAL daquela perna no EV teorico exato).
"""

import pytest

from parlay_ev_tracker.domain.models import Leg

pytestmark = pytest.mark.unit


class TestLegMarketOdds:
    def test_defaults_to_empty(self) -> None:
        # sem market_odds: perna so guarda a nossa odd (compat com CSV antigo)
        leg = Leg(market="m", selection="s", odds=2.0)
        assert leg.market_odds == ()

    def test_accepts_two_way_market(self) -> None:
        leg = Leg(market="corners", selection="over", odds=1.8, market_odds=(1.8, 2.05))
        assert leg.market_odds == (1.8, 2.05)

    def test_accepts_three_way_market(self) -> None:
        leg = Leg(market="result", selection="home", odds=2.5, market_odds=(2.5, 3.2, 2.9))
        assert leg.market_odds == (2.5, 3.2, 2.9)

    def test_rejects_single_outcome_market(self) -> None:
        # um mercado real tem >= 2 resultados; 1 via nao mede overround
        with pytest.raises(ValueError):
            Leg(market="m", selection="s", odds=1.8, market_odds=(1.8,))

    def test_rejects_market_odds_at_or_below_one(self) -> None:
        with pytest.raises(ValueError):
            Leg(market="m", selection="s", odds=1.8, market_odds=(1.8, 1.0))

    @pytest.mark.parametrize("bad", [float("nan"), float("inf")])
    def test_rejects_non_finite_market_odds(self, bad: float) -> None:
        # inf > 1.0 e True e nan <= 1.0 e False -> ambos escapariam de um guard
        # ingenuo de '> 1.0'; precisa de check de finitude explicito.
        with pytest.raises(ValueError):
            Leg(market="m", selection="s", odds=1.8, market_odds=(1.8, bad))


class TestLegMarketOddsConsistency:
    """Invariantes que mantem o EV exato HONESTO (auditoria adversarial)."""

    def test_rejects_when_our_odds_absent_from_market_odds(self) -> None:
        # nossa odd precisa ser UMA das vias -- senao as odds nao se cancelam na
        # derivacao e o EV exato pode inverter de sinal (anunciar EV positivo).
        with pytest.raises(ValueError):
            Leg(market="m", selection="s", odds=1.8, market_odds=(2.0, 2.1))

    def test_accepts_when_our_odds_present(self) -> None:
        leg = Leg(market="m", selection="s", odds=1.8, market_odds=(1.80, 2.05))
        assert leg.odds == pytest.approx(1.8)

    def test_rejects_sub_hundred_percent_market(self) -> None:
        # vias somando < 100% implicito (overround negativo) = book impossivel /
        # erro de digitacao; aceitar imprimiria EV exato positivo (fura a tese).
        with pytest.raises(ValueError):
            Leg(market="m", selection="s", odds=3.0, market_odds=(3.0, 3.0))

    def test_accepts_fair_market_zero_margin(self) -> None:
        # mercado justo (0% de margem) e o limite honesto: EV exato neutro (=1)
        leg = Leg(market="m", selection="s", odds=2.0, market_odds=(2.0, 2.0))
        assert leg.market_odds == (2.0, 2.0)
