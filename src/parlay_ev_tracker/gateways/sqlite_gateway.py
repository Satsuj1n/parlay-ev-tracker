"""Gateway de persistencia via SQLite (stdlib sqlite3).

Adaptador (Clean Arch): salva/recarrega ParsedBet do dominio em SQLite.
Espelha o csv_gateway -- a serializacao de market_odds e outcome usa o MESMO
formato ('1.8|2.05', Outcome.value) para manter um unico vocabulario na borda.

Schema (duas tabelas, relacao 1:N):
    bets(id PK, stake, placed_at, note)
    legs(id PK, bet_id FK, leg_index, market, selection, odds, event, market_odds, outcome)
A ordem de insercao das combinadas e a ordem das pernas (leg_index) sao
preservadas no load -- determinismo importa para relatorios reproduziveis.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from parlay_ev_tracker.domain.models import Bet, Leg, Outcome, ParsedBet

MARKET_ODDS_DELIM = "|"  # mesmo separador do csv_gateway (ex: "1.80|2.05")

_CREATE_BETS = """
CREATE TABLE IF NOT EXISTS bets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stake REAL NOT NULL,
    placed_at TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT ''
)
"""

_CREATE_LEGS = """
CREATE TABLE IF NOT EXISTS legs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bet_id INTEGER NOT NULL REFERENCES bets(id),
    leg_index INTEGER NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    odds REAL NOT NULL,
    event TEXT NOT NULL DEFAULT '',
    market_odds TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL
)
"""


def connect(path: str | Path) -> sqlite3.Connection:
    """Abre uma conexao SQLite. Aceita ':memory:' para bancos efemeros (testes)."""
    return sqlite3.connect(path)


def init_db(conn: sqlite3.Connection) -> None:
    """Cria as tabelas SE NAO existirem (idempotente -- seguro chamar varias vezes)."""
    conn.execute(_CREATE_BETS)
    conn.execute(_CREATE_LEGS)
    conn.commit()


def _serialize_market_odds(market_odds: tuple[float, ...]) -> str:
    """Serializa market_odds em 'o1|o2|...' (string vazia quando tupla vazia)."""
    return MARKET_ODDS_DELIM.join(repr(o) for o in market_odds)


def _parse_market_odds(raw: str) -> tuple[float, ...]:
    """Reconstroi market_odds da string serializada. Vazio -> () (sem market_odds).

    Cada via passa por float(); o Leg ainda revalida (>= 2 vias, cada odd > 1.0)
    ao ser reconstruido -- a fronteira de leitura tambem e fail-fast.
    """
    text = (raw or "").strip()
    if not text:
        return ()
    parts = [p.strip() for p in text.split(MARKET_ODDS_DELIM)]
    return tuple(float(p) for p in parts)


def save_parsed_bets(conn: sqlite3.Connection, bets: Sequence[ParsedBet]) -> None:
    """Persiste (append) ParsedBet no banco, gravando bet + pernas numa transacao.

    Usa o id auto-gerado de cada bet como FK das pernas. leg_index guarda a
    posicao original -- e como recuperamos a ordem das pernas no load.
    """
    for parsed in bets:
        bet = parsed.bet
        cursor = conn.execute(
            "INSERT INTO bets (stake, placed_at, note) VALUES (?, ?, ?)",
            (bet.stake, bet.placed_at.isoformat(), bet.note),
        )
        bet_id = cursor.lastrowid
        for index, (leg, outcome) in enumerate(zip(bet.legs, parsed.outcomes, strict=True)):
            conn.execute(
                "INSERT INTO legs "
                "(bet_id, leg_index, market, selection, odds, event, market_odds, outcome) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    bet_id,
                    index,
                    leg.market,
                    leg.selection,
                    leg.odds,
                    leg.event,
                    _serialize_market_odds(leg.market_odds),
                    outcome.value,
                ),
            )
    conn.commit()


def load_parsed_bets(conn: sqlite3.Connection) -> list[ParsedBet]:
    """Recarrega todos os ParsedBet, preservando ordem de insercao E das pernas.

    Ordena bets por id (ordem de insercao) e pernas por (bet_id, leg_index).
    Reconstroi os modelos do dominio, que revalidam tudo na fronteira.
    """
    bet_rows = conn.execute("SELECT id, stake, placed_at, note FROM bets ORDER BY id").fetchall()

    leg_rows = conn.execute(
        "SELECT bet_id, market, selection, odds, event, market_odds, outcome "
        "FROM legs ORDER BY bet_id, leg_index"
    ).fetchall()

    # Agrupa pernas por bet_id preservando a ordem ja garantida pelo ORDER BY.
    legs_by_bet: dict[int, list[tuple[Leg, Outcome]]] = {}
    for bet_id, market, selection, odds, event, market_odds, outcome in leg_rows:
        leg = Leg(
            market=market,
            selection=selection,
            odds=odds,
            event=event,
            market_odds=_parse_market_odds(market_odds),
        )
        legs_by_bet.setdefault(bet_id, []).append((leg, Outcome(outcome)))

    parsed: list[ParsedBet] = []
    for bet_id, stake, placed_at, note in bet_rows:
        leg_outcomes = legs_by_bet.get(bet_id, [])
        bet = Bet(
            legs=tuple(leg for leg, _ in leg_outcomes),
            stake=stake,
            placed_at=datetime.fromisoformat(placed_at),
            note=note,
        )
        parsed.append(ParsedBet(bet=bet, outcomes=tuple(o for _, o in leg_outcomes)))

    return parsed


def save_parsed_bets_to_db(path: str | Path, bets: Sequence[ParsedBet]) -> None:
    """Conveniencia por caminho: abre, garante schema, salva (append) e fecha.

    Traduz sqlite3.Error -> ValueError na fronteira: caminho invalido / sem
    permissao / DB corrompido viram erro de dominio (a CLI so trata ValueError/
    OSError, nunca a hierarquia de excecoes do sqlite3).
    """
    conn = None
    try:
        conn = connect(path)
        init_db(conn)
        save_parsed_bets(conn, bets)
    except sqlite3.Error as exc:
        raise ValueError(f"erro ao gravar no banco SQLite {str(path)!r}: {exc}") from exc
    finally:
        if conn is not None:
            conn.close()


def load_parsed_bets_from_db(path: str | Path) -> list[ParsedBet]:
    """Conveniencia por caminho: abre, garante schema, carrega e fecha.

    init_db aqui torna o load tolerante a um arquivo recem-criado (sem tabelas):
    cria o schema vazio e retorna []. Traduz sqlite3.Error -> ValueError na
    fronteira (arquivo nao-sqlite, diretorio, DB corrompido).
    """
    conn = None
    try:
        conn = connect(path)
        init_db(conn)
        return load_parsed_bets(conn)
    except sqlite3.Error as exc:
        raise ValueError(f"erro ao ler o banco SQLite {str(path)!r}: {exc}") from exc
    finally:
        if conn is not None:
            conn.close()
