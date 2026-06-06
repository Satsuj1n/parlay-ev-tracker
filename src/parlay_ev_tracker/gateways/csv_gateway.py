"""Gateway de entrada via CSV (formato 'long': uma linha por perna).

Adaptador (Clean Arch): converte linhas cruas em ParsedBet do dominio.
A logica de parsing/validacao e PURA (load_parsed_bets, sobre dicts em
memoria); o leitor de arquivo (load_parsed_bets_from_csv) e um adaptador fino.

Formato esperado (cabecalho obrigatorio):
    bet_id,placed_at,stake,event,market,selection,odds,outcome
Pernas com o mesmo bet_id formam uma combinada; stake/placed_at vem da
primeira linha do grupo (stake deve ser consistente entre as pernas).
"""

from __future__ import annotations

import csv
from collections.abc import Iterable, Mapping
from datetime import datetime
from math import isfinite
from pathlib import Path

from parlay_ev_tracker.domain.models import Bet, Leg, Outcome, ParsedBet

REQUIRED_COLUMNS = (
    "bet_id",
    "placed_at",
    "stake",
    "market",
    "selection",
    "odds",
    "outcome",
)


def _parse_float(value: str, field: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} invalido (esperado numero): {value!r}") from exc
    if not isfinite(result):  # rejeita inf/nan na fronteira (passariam guards numericos)
        raise ValueError(f"{field} deve ser finito: {value!r}")
    return result


MARKET_ODDS_DELIM = "|"  # separador das vias em market_odds (ex: "1.80|2.05")


def _parse_market_odds(value: str | None) -> tuple[float, ...]:
    """Parse a coluna OPCIONAL market_odds ('o1|o2|...'). Vazio/ausente -> ().

    Cada via passa pelo _parse_float (rejeita inf/nan); o Leg ainda valida
    >= 2 vias e cada odd > 1.0. Aqui so quebramos a string e numerizamos.
    """
    raw = (value or "").strip()
    if not raw:
        return ()
    parts = [p.strip() for p in raw.split(MARKET_ODDS_DELIM)]
    return tuple(_parse_float(p, "market_odds") for p in parts)


def _parse_outcome(value: str | None) -> Outcome:
    # StrEnum: Outcome("win") -> Outcome.WIN. Normaliza caixa/espacos.
    # `value or ""` cobre celula None (linha truncada) -> ValueError, nao AttributeError.
    key = (value or "").strip().lower()
    try:
        return Outcome(key)
    except ValueError as exc:
        valid = ", ".join(o.value for o in Outcome)
        raise ValueError(f"outcome invalido: {value!r} (use: {valid})") from exc


def _parse_datetime(value: str | None) -> datetime:
    try:
        return datetime.fromisoformat((value or "").strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"placed_at invalido (use ISO, ex 2026-06-05): {value!r}") from exc


def load_parsed_bets(rows: Iterable[Mapping[str, str]]) -> list[ParsedBet]:
    """Converte linhas (dicts) do CSV 'long' em ParsedBet, agrupando por bet_id.

    Valida nas fronteiras: colunas obrigatorias, bet_id nao-vazio, odds/stake
    numericos finitos, odds>1.0 (via Leg), outcome valido, stake consistente
    dentro do mesmo bet_id. Levanta ValueError em qualquer violacao.
    """
    grouped: dict[str, list[Mapping[str, str]]] = {}
    for row in rows:
        missing = [c for c in REQUIRED_COLUMNS if c not in row]
        if missing:
            raise ValueError(f"colunas faltando no CSV: {missing}")
        bet_id = (row["bet_id"] or "").strip()
        if not bet_id:
            raise ValueError("bet_id vazio: toda perna precisa de um bet_id")
        grouped.setdefault(bet_id, []).append(row)

    parsed: list[ParsedBet] = []
    for bet_id, group in grouped.items():
        legs: list[Leg] = []
        outcomes: list[Outcome] = []
        stakes: set[float] = set()
        for row in group:
            legs.append(
                Leg(
                    market=row["market"],
                    selection=row["selection"],
                    odds=_parse_float(row["odds"], "odds"),  # Leg valida odds > 1.0
                    event=row.get("event", ""),
                    # coluna opcional; Leg valida >= 2 vias e cada odd > 1.0
                    market_odds=_parse_market_odds(row.get("market_odds")),
                )
            )
            outcomes.append(_parse_outcome(row["outcome"]))
            stakes.add(_parse_float(row["stake"], "stake"))

        if len(stakes) != 1:
            raise ValueError(f"stake inconsistente no bet_id {bet_id!r}: {sorted(stakes)}")

        bet = Bet(
            legs=tuple(legs),
            stake=stakes.pop(),
            placed_at=_parse_datetime(group[0]["placed_at"]),
        )
        parsed.append(ParsedBet(bet=bet, outcomes=tuple(outcomes)))

    return parsed


def load_parsed_bets_from_csv(path: str | Path) -> list[ParsedBet]:
    """Le um arquivo CSV e delega para load_parsed_bets (adaptador fino).

    encoding='utf-8-sig' remove o BOM de exports de Excel/Sheets (no-op sem BOM).
    """
    with open(path, newline="", encoding="utf-8-sig") as f:
        return load_parsed_bets(list(csv.DictReader(f)))
