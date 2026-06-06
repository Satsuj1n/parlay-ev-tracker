"""Modelos de dominio do rastreador de EV de combinadas.

Tudo imutavel (frozen dataclass): um snapshot de odds ou uma aposta nunca
deve mudar depois de criado. Isso mantem a matematica de EV reproduzivel e
livre de efeitos colaterais.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Outcome(StrEnum):
    """Resultado de uma perna individual da combinada."""

    WIN = "win"
    LOSE = "lose"
    VOID = "void"  # push: jogo cancelado/mercado anulado -> perna sai do calculo
    PENDING = "pending"


class BetStatus(StrEnum):
    """Status final de uma combinada ja liquidada."""

    WIN = "win"
    LOSE = "lose"
    VOID = "void"  # todas as pernas anuladas -> stake devolvida


@dataclass(frozen=True, slots=True)
class Leg:
    """Uma selecao dentro da combinada (ex: 'mais de 8 escanteios')."""

    market: str
    selection: str
    odds: float
    event: str = ""  # ex: "Flamengo x Palmeiras"

    def __post_init__(self) -> None:
        if self.odds <= 1.0:
            raise ValueError(f"odds decimais devem ser > 1.0, recebido {self.odds}")


@dataclass(frozen=True, slots=True)
class Bet:
    """Uma combinada apostada (em papel) num dado momento."""

    legs: tuple[Leg, ...]
    stake: float
    placed_at: datetime
    note: str = ""

    def __post_init__(self) -> None:
        if not self.legs:
            raise ValueError("uma combinada precisa de ao menos 1 perna")
        if self.stake <= 0:
            raise ValueError(f"stake deve ser > 0, recebido {self.stake}")


@dataclass(frozen=True, slots=True)
class BetResult:
    """Liquidacao de uma combinada contra os resultados reais."""

    status: BetStatus
    effective_odds: float  # produto das odds que contam (perna void = 1.0)
    payout: float  # quanto volta (0 se perdeu)
    profit: float  # payout - stake


@dataclass(frozen=True, slots=True)
class SettledBet:
    """Uma combinada ja liquidada: a aposta original + o resultado dela.

    Composicao em vez de herdar/inchar BetResult: cada tipo guarda uma
    responsabilidade (Bet = o que foi apostado; BetResult = como terminou).
    """

    bet: Bet
    result: BetResult


@dataclass(frozen=True, slots=True)
class ParsedBet:
    """Uma combinada lida da entrada (ex: CSV), ainda NAO liquidada: a aposta
    + o resultado declarado de cada perna (pode conter PENDING).

    Simetrico a SettledBet (Bet + BetResult), mas pre-liquidacao.
    """

    bet: Bet
    outcomes: tuple[Outcome, ...]

    def __post_init__(self) -> None:
        if len(self.outcomes) != len(self.bet.legs):
            raise ValueError(f"{len(self.outcomes)} resultados para {len(self.bet.legs)} pernas")
