"""Simulacao de staking sobre combinadas ja liquidadas.

Contraponto ao bankroll_curve de report.py: la a curva usa os stakes REAIS
('as-recorded'); aqui a curva e strategy-driven -- 'e se eu tivesse apostado
flat? %? Kelly?' sobre os MESMOS resultados liquidados.

A estrategia e injetada (Strategy pattern via Protocol): a simulacao nao sabe
como o stake e calculado, so aplica o resultado RECORDADO. Isso mantem cada
politica de stake isolada e testavel, e permite somar novas sem tocar em
simulate (Open/Closed).

Funcoes puras, sem I/O. So matematica sobre SettledBet.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from parlay_ev_tracker.core.ev import combined_odds, implied_probability, overround
from parlay_ev_tracker.domain.models import BetStatus, SettledBet


class StakingStrategy(Protocol):
    """Politica de quanto apostar dado o estado atual da banca e a aposta.

    Contrato minimo (duck typing): qualquer objeto com stake_for serve. A
    simulacao depende so deste Protocol, nunca das classes concretas.
    """

    def stake_for(self, bankroll: float, settled: SettledBet) -> float:
        """Stake a arriscar nesta combinada, dada a banca atual."""
        ...


@dataclass(frozen=True, slots=True)
class FlatStake:
    """Aposta fixa: sempre o mesmo valor, limitado pela banca disponivel.

    min(amount, bankroll) evita apostar mais do que se tem (banca pequena).
    """

    amount: float

    def __post_init__(self) -> None:
        if self.amount <= 0:
            raise ValueError(f"amount deve ser > 0, recebido {self.amount}")

    def stake_for(self, bankroll: float, settled: SettledBet) -> float:
        return min(self.amount, bankroll)


@dataclass(frozen=True, slots=True)
class PercentStake:
    """Aposta proporcional: uma fracao fixa da banca atual (percent-of-bankroll).

    Como e fracao da banca corrente, encolhe nas perdas e cresce nos ganhos --
    nunca ultrapassa a banca (0 < fraction <= 1).
    """

    fraction: float

    def __post_init__(self) -> None:
        if not 0.0 < self.fraction <= 1.0:
            raise ValueError(f"fraction deve estar em (0, 1], recebido {self.fraction}")

    def stake_for(self, bankroll: float, settled: SettledBet) -> float:
        return self.fraction * bankroll


@dataclass(frozen=True, slots=True)
class KellyStake:
    """Kelly fracionado sobre a combinada (fraction*f_star da banca).

    f_star = (b*p - (1-p)) / b, onde:
      - b = odd combinada - 1 (lucro liquido por unidade se a combinada bate);
      - p = probabilidade de vitoria ESTIMADA da combinada.

    Estimativa de p (decisao de design -- usar a melhor info disponivel):
      - Se TODAS as pernas tem market_odds: p justa de-vigada =
        produto( (1/o_i) / (1 + overround(market_odds_i)) ). Tira a margem de
        cada mercado antes de compor -- a prob 'honesta', sem o vig da casa.
      - Senao: p = 1/combined_odds (precificada, AINDA com vig). Sem as vias do
        mercado nao da pra de-vigar. Aqui p*combined_odds == 1 por construcao,
        logo f_star == 0 SEMPRE -- sem market_odds, Kelly nunca aposta.

    Kelly so aposta em EV positivo. Mas o Leg exige overround >= 0 nas
    market_odds, entao a prob de-vigada da f_star <= 0; e a implicita da
    f_star == 0. Resultado: para QUALQUER combinada VALIDA, Kelly aposta 0 --
    a tese do projeto virada teorema. O ramo positivo so seria alcancado por um
    mercado de overround negativo, que o Leg rejeita na fronteira do dominio.
    """

    fraction: float

    def __post_init__(self) -> None:
        if not 0.0 < self.fraction <= 1.0:
            raise ValueError(f"fraction deve estar em (0, 1], recebido {self.fraction}")

    def stake_for(self, bankroll: float, settled: SettledBet) -> float:
        legs = settled.bet.legs
        odds = [leg.odds for leg in legs]
        combined = combined_odds(odds)
        b = combined - 1.0  # lucro liquido por unidade apostada

        # p de-vigada se houver market_odds em TODAS as pernas; senao, implicita.
        if all(leg.market_odds for leg in legs):
            p = 1.0
            for leg in legs:
                fair_leg = implied_probability(leg.odds) / (1.0 + overround(leg.market_odds))
                p *= fair_leg
        else:
            p = implied_probability(combined)

        f_star = (b * p - (1.0 - p)) / b
        # f_star <= 0 em -EV -> max(0, ...) zera a aposta (nao apostar e otimo).
        return max(0.0, self.fraction * f_star) * bankroll


def simulate(
    settled: Sequence[SettledBet], starting: float, strategy: StakingStrategy
) -> list[float]:
    """Curva de banca simulada aplicando `strategy` sobre combinadas liquidadas.

    Retorna len(settled)+1 pontos (o primeiro e `starting`). Para cada combinada
    a estrategia decide o stake sobre a banca CORRENTE; aplicamos entao o
    resultado RECORDADO (nao re-liquidamos -- o desfecho ja aconteceu):
      - WIN  -> banca += stake * (effective_odds - 1)  (lucro liquido)
      - LOSE -> banca -= stake
      - VOID -> sem mudanca (push: stake devolvida)

    Banca <= 0 (quebrou) -> os pontos restantes ficam 0.0 (nao da pra apostar
    com banca zerada/negativa). starting > 0 senao ValueError (fail-fast).
    """
    if starting <= 0:
        raise ValueError(f"banca inicial deve ser > 0, recebido {starting}")

    curve = [starting]
    bankroll = starting
    broke = False
    for s in settled:
        if broke:
            # Ja quebrou numa rodada anterior: trava em 0.0 ate o fim da curva.
            curve.append(0.0)
            continue

        stake = strategy.stake_for(bankroll, s)
        status = s.result.status
        if status is BetStatus.WIN:
            bankroll += stake * (s.result.effective_odds - 1.0)
        elif status is BetStatus.LOSE:
            bankroll -= stake
        # VOID: stake devolvida -> banca inalterada.

        if bankroll <= 0:
            bankroll = 0.0
            broke = True
        curve.append(bankroll)

    return curve
