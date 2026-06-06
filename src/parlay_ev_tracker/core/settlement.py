"""Liquidacao de combinadas contra resultados reais -- LOGICA DE NEGOCIO.

>>> Esta funcao e SUA pra implementar (modo aprendizado). <<<

Regras (especificadas pelos testes em tests/test_settlement.py):
  - A combinada paga so se TODAS as pernas que valem deram WIN.
  - Qualquer perna LOSE -> a combinada inteira perde (payout 0, profit -stake).
  - Perna VOID (push) sai do calculo: a odd dela vira 1.0, mas as demais
    pernas ainda precisam vencer.
  - Todas as pernas VOID -> stake devolvida (status VOID, profit 0).
  - Numero de resultados precisa bater com o numero de pernas (senao ValueError).
"""

from __future__ import annotations

from collections.abc import Sequence

from parlay_ev_tracker.core.ev import combined_odds
from parlay_ev_tracker.domain.models import Bet, BetResult, BetStatus, Outcome


def settle_parlay(bet: Bet, leg_outcomes: Sequence[Outcome]) -> BetResult:
    """Liquida uma combinada e devolve o BetResult.

    Ordem dos checks (decisao de design -- a ordem E a logica de negocio aqui):
      1) contagem de resultados != numero de pernas -> ValueError (fail-fast no boundary)
      2) qualquer perna PENDING                     -> ValueError (combinada em aberto)
      3) qualquer perna LOSE                        -> perde tudo (payout 0, profit -stake)
      4) restou alguma WIN (perna VOID conta 1.0)   -> paga o produto das odds que valem
      5) foi tudo VOID                              -> push: stake devolvida (status VOID)

    PENDING vem ANTES de LOSE de proposito: settle_parlay e LIQUIDACAO FINAL.
    Uma combinada com qualquer perna em aberto NAO esta resolvida, entao recusamos
    liquidar (fail-fast) em vez de emitir um BetResult que parece final mas pode
    mudar quando a perna resolver. "liquidacao-final-apenas" > "dead-leg-kills-now".
    """
    if len(leg_outcomes) != len(bet.legs):
        raise ValueError(
            f"numero de resultados ({len(leg_outcomes)}) != numero de pernas ({len(bet.legs)})"
        )

    # (2) Guard de pre-condicao: uma combinada com perna em aberto NAO esta
    # liquidada. Liquida-la produziria um BetResult que parece final mas pode
    # mudar quando a perna resolver -- entao recusamos liquidar (fail-fast).
    # Isso vem ANTES do LOSE: "liquidacao-final-apenas" > "dead-leg-kills-now".
    if any(outcome is Outcome.PENDING for outcome in leg_outcomes):
        raise ValueError("combinada ainda em aberto: ha perna(s) PENDING, nao da pra liquidar")

    # (3) Qualquer LOSE derruba a combinada inteira: payout 0, profit -stake.
    if any(outcome is Outcome.LOSE for outcome in leg_outcomes):
        return BetResult(
            status=BetStatus.LOSE,
            effective_odds=1.0,
            payout=0.0,
            profit=-bet.stake,
        )

    # Chegou aqui: so existem WIN e/ou VOID. Pernas que contam = WIN
    # (cada VOID sai do calculo virando odd 1.0).
    winning_odds = [
        leg.odds
        for leg, outcome in zip(bet.legs, leg_outcomes, strict=True)
        if outcome is Outcome.WIN
    ]

    # (5) Nenhuma WIN sobrou -> foi tudo VOID -> push: devolve a stake.
    if not winning_odds:
        return BetResult(
            status=BetStatus.VOID,
            effective_odds=1.0,
            payout=bet.stake,
            profit=0.0,
        )

    # (4) Caso vencedor: produto das odds das pernas WIN.
    effective_odds = combined_odds(winning_odds)
    payout = bet.stake * effective_odds
    return BetResult(
        status=BetStatus.WIN,
        effective_odds=effective_odds,
        payout=payout,
        profit=payout - bet.stake,
    )
