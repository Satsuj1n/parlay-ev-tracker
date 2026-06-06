"""Relatorio de EV sobre um conjunto de combinadas liquidadas.

O 'contador da verdade' do projeto. Confronta tres coisas:
  - o que a casa precificou (probabilidade implicita media);
  - o que de fato aconteceu (ROI / retorno realizado por R$1 -- RUIDOSO,
    precisa de amostra grande);
  - o EV TEORICO a-priori (da matematica da margem composta -- nao depende
    de sorte de amostra; ancora a tese).

Funcoes puras, sem I/O.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from parlay_ev_tracker.core.ev import (
    combined_odds,
    exact_theoretical_return_per_unit,
    implied_probability,
    overround,
    theoretical_return_per_unit,
)
from parlay_ev_tracker.domain.models import BetStatus, SettledBet

DEFAULT_LEG_MARGIN = 0.05  # margem (overround) tipica assumida por perna ~5%
MIN_DECIDED_FOR_SIGNIFICANCE = 30  # abaixo disso, ROI/retorno realizado sao ruido


@dataclass(frozen=True, slots=True)
class EvReport:
    """Resumo agregado de um conjunto de combinadas liquidadas."""

    n_bets: int
    n_won: int
    n_lost: int
    n_void: int
    n_decided: int  # n_won + n_lost (combinadas resolvidas; VOID fora)
    total_staked: float
    total_returned: float
    net_profit: float  # total_returned - total_staked
    roi: float  # net_profit / total_staked (lucro por real arriscado)
    hit_rate: float  # n_won / n_decided (acerto entre as DECIDIDAS; VOID fora)
    avg_implied_win_prob: float  # media de 1/odd_combinada nas DECIDIDAS, por APOSTA
    avg_implied_win_prob_weighted: float  # idem, ponderada por stake (casa com ROI, por R$)
    realized_return_per_unit: float  # total_returned / total_staked (R$ que volta por R$1)
    assumed_leg_margin: float  # margem por perna usada no calculo teorico
    avg_theoretical_return_per_unit: float  # media de 1/(1+m)^N (a-priori, sem sorte)
    is_sample_significant: bool  # n_decided >= MIN_DECIDED_FOR_SIGNIFICANCE
    # EV teorico EXATO (overround real via market_odds). None quando NENHUMA
    # combinada tem market_odds em todas as pernas. Defaults => nao quebra quem
    # constroi EvReport sem esses campos.
    avg_exact_theoretical_return_per_unit: float | None = None  # media de 1/prod(1+m_i)
    n_with_market_odds: int = 0  # combinadas usadas no calculo exato (cobertura total)


def build_ev_report(
    settled: Sequence[SettledBet], assumed_leg_margin: float = DEFAULT_LEG_MARGIN
) -> EvReport:
    """Agrega um conjunto de combinadas liquidadas num EvReport.

    `assumed_leg_margin` e a margem por perna usada para o EV teorico a-priori
    (default ~5%). Levanta ValueError em lista vazia -- fail-fast, consistente
    com os demais boundaries do dominio.
    """
    if not settled:
        raise ValueError("sem combinadas liquidadas para reportar")

    n_bets = len(settled)
    n_won = sum(1 for s in settled if s.result.status is BetStatus.WIN)
    n_lost = sum(1 for s in settled if s.result.status is BetStatus.LOSE)
    n_void = sum(1 for s in settled if s.result.status is BetStatus.VOID)
    n_decided = n_won + n_lost  # VOID nao e decidida: stake devolvida, sai das taxas

    total_staked = sum(s.bet.stake for s in settled)
    total_returned = sum(s.result.payout for s in settled)
    net_profit = total_returned - total_staked

    # Prob. implicita media = 1 / (produto das odds apostadas), so nas DECIDIDAS --
    # compara maca-com-maca com o hit_rate (ambos sobre combinadas resolvidas). VOID
    # devolve stake e nao informa acerto, entao fica de fora. n_decided==0 -> 0.0.
    decided = [s for s in settled if s.result.status is not BetStatus.VOID]
    avg_implied_win_prob = (
        sum(implied_probability(combined_odds([leg.odds for leg in s.bet.legs])) for s in decided)
        / n_decided
        if n_decided
        else 0.0
    )

    # Versao ponderada por stake: cada decidida pesa pela propria stake -- casa com
    # ROI/retorno realizado (por R$). Igual a equal-weight quando stakes uniformes.
    decided_stake = sum(s.bet.stake for s in decided)
    avg_implied_win_prob_weighted = (
        sum(
            s.bet.stake * implied_probability(combined_odds([leg.odds for leg in s.bet.legs]))
            for s in decided
        )
        / decided_stake
        if decided_stake
        else 0.0
    )

    # EV teorico a-priori: media do retorno bruto esperado 1/(1+m)^N por combinada.
    # NAO depende do resultado realizado -- e a prova matematica do EV negativo.
    avg_theoretical_return_per_unit = (
        sum(theoretical_return_per_unit(len(s.bet.legs), assumed_leg_margin) for s in settled)
        / n_bets
    )

    # EV teorico EXATO: so para combinadas com market_odds em TODAS as pernas.
    # Cobertura parcial nao da -- nao da pra compor a margem real da combinada
    # inteira sem o overround de cada perna. Sem nenhuma qualificada -> None.
    qualifying = [s for s in settled if all(leg.market_odds for leg in s.bet.legs)]
    n_with_market_odds = len(qualifying)
    avg_exact_theoretical_return_per_unit: float | None = (
        sum(
            exact_theoretical_return_per_unit([overround(leg.market_odds) for leg in s.bet.legs])
            for s in qualifying
        )
        / n_with_market_odds
        if qualifying
        else None
    )

    # total_staked > 0 garantido: lista nao-vazia e Bet valida stake > 0.
    return EvReport(
        n_bets=n_bets,
        n_won=n_won,
        n_lost=n_lost,
        n_void=n_void,
        total_staked=total_staked,
        total_returned=total_returned,
        net_profit=net_profit,
        roi=net_profit / total_staked,
        n_decided=n_decided,
        hit_rate=n_won / n_decided if n_decided else 0.0,
        avg_implied_win_prob=avg_implied_win_prob,
        avg_implied_win_prob_weighted=avg_implied_win_prob_weighted,
        realized_return_per_unit=total_returned / total_staked,
        assumed_leg_margin=assumed_leg_margin,
        avg_theoretical_return_per_unit=avg_theoretical_return_per_unit,
        is_sample_significant=n_decided >= MIN_DECIDED_FOR_SIGNIFICANCE,
        avg_exact_theoretical_return_per_unit=avg_exact_theoretical_return_per_unit,
        n_with_market_odds=n_with_market_odds,
    )


def bankroll_curve(settled: Sequence[SettledBet], starting: float) -> list[float]:
    """Curva da banca ao longo do tempo, a partir de `starting`.

    Modo 'as-recorded': usa os stakes REAIS de cada combinada (lucro acumulado).
    Retorna len(settled)+1 pontos (o primeiro e a banca inicial). Estrategias de
    staking (flat fixo, %, Kelly) ficam para uma simulacao strategy-driven futura.
    """
    if starting <= 0:
        raise ValueError(f"banca inicial deve ser > 0, recebido {starting}")

    curve = [starting]
    balance = starting
    for s in settled:
        balance += s.result.profit
        curve.append(balance)
    return curve
