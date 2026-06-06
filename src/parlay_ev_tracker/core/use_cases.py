"""Casos de uso: orquestram dominio + entrada, sem I/O direto.

Ficam entre os gateways (que trazem ParsedBet) e o relatorio (que consome
SettledBet). Puro -> testavel sem disco.
"""

from __future__ import annotations

from collections.abc import Sequence

from parlay_ev_tracker.core.settlement import settle_parlay
from parlay_ev_tracker.domain.models import Outcome, ParsedBet, SettledBet


def settle_parsed_bets(
    parsed: Sequence[ParsedBet],
) -> tuple[list[SettledBet], list[ParsedBet]]:
    """Separa combinadas resolvidas das pendentes e liquida as resolvidas.

    Retorna (settled, pending). Uma combinada com QUALQUER perna PENDING vai
    para `pending` (nao da pra liquidar -- ver settle_parlay); as demais sao
    liquidadas. Preserva a ordem de entrada em cada lista.
    """
    settled: list[SettledBet] = []
    pending: list[ParsedBet] = []
    for pb in parsed:
        if Outcome.PENDING in pb.outcomes:
            pending.append(pb)
        else:
            result = settle_parlay(pb.bet, list(pb.outcomes))
            settled.append(SettledBet(bet=pb.bet, result=result))
    return settled, pending
