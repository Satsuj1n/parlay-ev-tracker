"""Funcoes puras de valor esperado e probabilidade implicita.

Sem I/O, sem estado -- so matematica. E o nucleo honesto do projeto:
traduz odds em probabilidade e mede a margem da casa (overround).
"""

from __future__ import annotations

from collections.abc import Sequence
from math import isfinite, prod


def implied_probability(decimal_odds: float) -> float:
    """Probabilidade implicita de uma odd decimal: 1 / odds.

    Atencao: inclui a margem da casa -- nao e a probabilidade 'justa',
    e a precificada pelo book.
    """
    if decimal_odds <= 1.0:
        raise ValueError(f"odds decimais devem ser > 1.0, recebido {decimal_odds}")
    return 1.0 / decimal_odds


def combined_odds(legs_odds: Sequence[float]) -> float:
    """Odd combinada = produto das odds das pernas (o multiplicador total)."""
    if not legs_odds:
        raise ValueError("e preciso ao menos 1 perna para combinar odds")
    return float(prod(legs_odds))


def overround(market_odds: Sequence[float]) -> float:
    """Margem da casa num mercado completo: soma das prob. implicitas - 1.

    Mercado justo soma 1.0 (0% de margem). Casas reais somam > 1.0.
    Ex: [1.91, 1.91] -> ~0.047 (4.7% de vantagem da casa).
    """
    if not market_odds:
        raise ValueError("mercado precisa de ao menos 1 odd")
    return sum(implied_probability(o) for o in market_odds) - 1.0


def theoretical_return_per_unit(n_legs: int, leg_margin: float) -> float:
    """Retorno bruto ESPERADO por R$1 numa combinada de `n_legs` pernas, dado
    que cada perna vem de um mercado com margem (overround) `leg_margin`.

    Derivacao (por que isso prova o EV negativo, independente de sorte):
      - A odd oferecida o_i ja embute a margem: 1/o_i SUPERESTIMA a prob justa.
        De-vig proporcional -> p_justa_i = (1/o_i) / (1 + leg_margin).
      - A combinada paga O = produto(o_i) se TODAS as pernas vencerem.
      - EV bruto por R$1 = P(todas) * O
            = produto(p_justa_i) * produto(o_i)
            = [produto(1/o_i) / (1+m)^N] * produto(o_i)
            = 1 / (1 + m)^N          <-- as odds se cancelam!
      Sobra so a margem COMPOSTA. Por isso combinar pernas piora o EV.

    Ex.: (n_legs=10, leg_margin=0.05) -> 1/1.05^10 ~ 0.614 (volta R$0,61 por R$1).
    """
    if n_legs < 1:
        raise ValueError(f"n_legs deve ser >= 1, recebido {n_legs}")
    if not isfinite(leg_margin) or leg_margin < 0:
        raise ValueError(f"leg_margin deve ser finito e >= 0, recebido {leg_margin}")
    # Margem composta: (1+m)^N no denominador (parenteses explicitos por clareza).
    return 1.0 / ((1.0 + leg_margin) ** n_legs)


def theoretical_ev_per_unit(n_legs: int, leg_margin: float) -> float:
    """EV liquido por R$1 (negativo quando ha margem): retorno bruto - 1."""
    return theoretical_return_per_unit(n_legs, leg_margin) - 1.0
