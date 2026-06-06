"""Gateway de odds via API sancionada (the-odds-api.com) -- NAO scraping.

Adaptador (Clean Arch): consome a API publica the-odds-api e converte o JSON
cru em value types imutaveis (EventOdds/MarketOdds/OutcomeOdds). O dominio de
EV (core.ev.overround) consome esses prices sem saber de onde vieram.

Injecao de dependencia: fetch_odds recebe `http_get` (Callable[[str], str] que
retorna o BODY) -- assim o parsing e testavel sem rede. _default_http_get e o
adaptador real sobre urllib (stdlib, zero libs externas), nao testado contra rede.

Para cada evento usamos o PRIMEIRO bookmaker (basta um book para medir o
overround real do mercado; comparar books fica para um agregador futuro).
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

from parlay_ev_tracker.core.ev import overround

ODDS_API_BASE = "https://api.the-odds-api.com/v4/sports"
HTTP_TIMEOUT_SECONDS = 15  # urlopen sem timeout pendura o processo indefinidamente


@dataclass(frozen=True, slots=True)
class OutcomeOdds:
    """Uma via precificada de um mercado (ex: 'Flamengo' @ 1.91)."""

    name: str
    price: float


@dataclass(frozen=True, slots=True)
class MarketOdds:
    """Um mercado de um bookmaker (ex: 'h2h') com suas vias precificadas."""

    key: str
    outcomes: tuple[OutcomeOdds, ...]


@dataclass(frozen=True, slots=True)
class EventOdds:
    """Um evento com os mercados do primeiro bookmaker disponivel.

    `markets` vazio => o evento veio sem bookmakers (ainda nao precificado);
    nao e erro -- so nao ha o que medir.
    """

    event_id: str
    home: str
    away: str
    commence_time: str
    markets: tuple[MarketOdds, ...]


def _default_http_get(url: str) -> str:
    """Adaptador real: GET via urllib e retorna o body decodificado em utf-8.

    Stdlib pura (sem requests). timeout explicito para nao pendurar o processo.
    NAO testado contra rede real -- por isso fetch_odds injeta http_get nos testes.
    """
    with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT_SECONDS) as response:  # noqa: S310
        return response.read().decode("utf-8")


def _build_url(sport: str, *, api_key: str, regions: str, markets: str) -> str:
    """Monta a URL the-odds-api (oddsFormat=decimal fixo -- so trabalhamos em decimal)."""
    return (
        f"{ODDS_API_BASE}/{sport}/odds/"
        f"?apiKey={api_key}&regions={regions}&markets={markets}&oddsFormat=decimal"
    )


def _parse_market(raw_market: dict) -> MarketOdds:
    """Converte um market cru ({key, outcomes:[{name, price}]}) em MarketOdds."""
    outcomes = tuple(
        OutcomeOdds(name=o["name"], price=float(o["price"])) for o in raw_market.get("outcomes", [])
    )
    return MarketOdds(key=raw_market["key"], outcomes=outcomes)


def _parse_event(raw_event: dict) -> EventOdds:
    """Converte um evento cru em EventOdds usando o PRIMEIRO bookmaker.

    Sem bookmakers (lista vazia/ausente) -> markets=() (evento ainda nao
    precificado, nao e erro).
    """
    bookmakers = raw_event.get("bookmakers", [])
    markets: tuple[MarketOdds, ...] = ()
    if bookmakers:
        markets = tuple(_parse_market(m) for m in bookmakers[0].get("markets", []))
    return EventOdds(
        event_id=raw_event["id"],
        home=raw_event["home_team"],
        away=raw_event["away_team"],
        commence_time=raw_event["commence_time"],
        markets=markets,
    )


def fetch_odds(
    sport: str,
    *,
    api_key: str,
    regions: str = "eu",
    markets: str = "h2h",
    http_get: Callable[[str], str] = _default_http_get,
) -> list[EventOdds]:
    """Busca odds de um esporte na the-odds-api e parseia em EventOdds.

    Fail-fast na fronteira: api_key vazia/None -> ValueError (a API exige a
    chave; melhor falhar com mensagem clara do que mandar uma request invalida).
    JSON invalido -> ValueError. Corpo '[]' -> lista vazia.
    """
    if not api_key:
        raise ValueError("defina ODDS_API_KEY")

    url = _build_url(sport, api_key=api_key, regions=regions, markets=markets)
    body = http_get(url)
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ValueError(f"resposta da the-odds-api nao e JSON valido: {exc}") from exc

    if not isinstance(payload, list):
        raise ValueError(
            f"the-odds-api deveria retornar uma lista de eventos, recebido {type(payload).__name__}"
        )

    # Extracao por campo e fail-fast: schema drift / registro parcial / envelope
    # de erro em formato inesperado viram ValueError com contexto, nunca um
    # KeyError/AttributeError cru escapando ate a CLI como traceback.
    try:
        return [_parse_event(event) for event in payload]
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"evento da the-odds-api com formato inesperado: {exc!r}") from exc


def market_overround(market: MarketOdds) -> float:
    """Margem da casa nesse mercado: reusa core.ev.overround sobre os prices.

    Mercado vazio (sem outcomes) propaga o ValueError de overround -- fail-fast.
    """
    return overround([o.price for o in market.outcomes])
