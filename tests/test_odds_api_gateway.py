"""Especificacao (via testes) do gateway de odds da the-odds-api.

http_get e INJETADO com JSON canonico da the-odds-api -- os testes NUNCA batem
na rede. _default_http_get (urllib) nao e exercitado aqui de proposito.
"""

import json

import pytest

from parlay_ev_tracker.core.ev import overround
from parlay_ev_tracker.gateways.odds_api_gateway import (
    EventOdds,
    MarketOdds,
    OutcomeOdds,
    fetch_odds,
    market_overround,
)

pytestmark = pytest.mark.unit


# JSON realista da the-odds-api: um evento h2h 2-way com um bookmaker.
_ONE_EVENT_H2H = json.dumps(
    [
        {
            "id": "abc123",
            "sport_key": "soccer_brazil_campeonato",
            "commence_time": "2026-06-10T18:00:00Z",
            "home_team": "Flamengo",
            "away_team": "Palmeiras",
            "bookmakers": [
                {
                    "key": "pinnacle",
                    "title": "Pinnacle",
                    "markets": [
                        {
                            "key": "h2h",
                            "outcomes": [
                                {"name": "Flamengo", "price": 1.91},
                                {"name": "Palmeiras", "price": 1.95},
                            ],
                        }
                    ],
                }
            ],
        }
    ]
)


def _stub_http_get(body: str):
    """Devolve um http_get que ignora a URL e retorna sempre o mesmo body."""
    return lambda _url: body


class TestFetchOdds:
    def test_parses_single_h2h_two_way_event(self) -> None:
        events = fetch_odds(
            "soccer_brazil_campeonato", api_key="k", http_get=_stub_http_get(_ONE_EVENT_H2H)
        )

        assert len(events) == 1
        event = events[0]
        assert isinstance(event, EventOdds)
        assert event.event_id == "abc123"
        assert event.home == "Flamengo"
        assert event.away == "Palmeiras"
        assert event.commence_time == "2026-06-10T18:00:00Z"
        assert len(event.markets) == 1

        market = event.markets[0]
        assert isinstance(market, MarketOdds)
        assert market.key == "h2h"
        assert len(market.outcomes) == 2
        assert market.outcomes[0] == OutcomeOdds(name="Flamengo", price=1.91)
        assert market.outcomes[1].name == "Palmeiras"
        assert market.outcomes[1].price == pytest.approx(1.95)

    def test_builds_expected_the_odds_api_url(self) -> None:
        # captura a URL montada -- prova que segue o contrato da the-odds-api
        captured: dict[str, str] = {}

        def capturing_get(url: str) -> str:
            captured["url"] = url
            return "[]"

        fetch_odds(
            "soccer_epl", api_key="secret", regions="uk", markets="h2h", http_get=capturing_get
        )

        url = captured["url"]
        assert url.startswith("https://api.the-odds-api.com/v4/sports/soccer_epl/odds/")
        assert "apiKey=secret" in url
        assert "regions=uk" in url
        assert "markets=h2h" in url
        assert "oddsFormat=decimal" in url

    def test_uses_first_bookmaker_only(self) -> None:
        body = json.dumps(
            [
                {
                    "id": "e1",
                    "commence_time": "2026-06-10T18:00:00Z",
                    "home_team": "A",
                    "away_team": "B",
                    "bookmakers": [
                        {
                            "key": "first",
                            "markets": [
                                {
                                    "key": "h2h",
                                    "outcomes": [
                                        {"name": "A", "price": 2.0},
                                        {"name": "B", "price": 2.0},
                                    ],
                                }
                            ],
                        },
                        {
                            "key": "second",
                            "markets": [
                                {
                                    "key": "h2h",
                                    "outcomes": [
                                        {"name": "A", "price": 9.99},
                                        {"name": "B", "price": 9.99},
                                    ],
                                }
                            ],
                        },
                    ],
                }
            ]
        )
        events = fetch_odds("s", api_key="k", http_get=_stub_http_get(body))
        # so o primeiro book entra -> prices 2.0/2.0, nunca 9.99
        prices = [o.price for o in events[0].markets[0].outcomes]
        assert prices == pytest.approx([2.0, 2.0])

    def test_parses_multiple_events(self) -> None:
        body = json.dumps(
            [
                {
                    "id": "e1",
                    "commence_time": "2026-06-10T18:00:00Z",
                    "home_team": "A",
                    "away_team": "B",
                    "bookmakers": [
                        {
                            "key": "bk",
                            "markets": [
                                {
                                    "key": "h2h",
                                    "outcomes": [
                                        {"name": "A", "price": 1.8},
                                        {"name": "B", "price": 2.1},
                                    ],
                                }
                            ],
                        }
                    ],
                },
                {
                    "id": "e2",
                    "commence_time": "2026-06-11T20:00:00Z",
                    "home_team": "C",
                    "away_team": "D",
                    "bookmakers": [
                        {
                            "key": "bk",
                            "markets": [
                                {
                                    "key": "h2h",
                                    "outcomes": [
                                        {"name": "C", "price": 2.5},
                                        {"name": "D", "price": 1.6},
                                    ],
                                }
                            ],
                        }
                    ],
                },
            ]
        )
        events = fetch_odds("s", api_key="k", http_get=_stub_http_get(body))
        assert [e.event_id for e in events] == ["e1", "e2"]
        assert events[1].home == "C"
        assert events[1].markets[0].outcomes[0].price == pytest.approx(2.5)

    def test_empty_body_returns_empty_list(self) -> None:
        events = fetch_odds("s", api_key="k", http_get=_stub_http_get("[]"))
        assert events == []

    def test_event_without_bookmakers_has_no_markets(self) -> None:
        body = json.dumps(
            [
                {
                    "id": "e1",
                    "commence_time": "2026-06-10T18:00:00Z",
                    "home_team": "A",
                    "away_team": "B",
                    "bookmakers": [],
                }
            ]
        )
        events = fetch_odds("s", api_key="k", http_get=_stub_http_get(body))
        assert len(events) == 1
        assert events[0].markets == ()

    def test_event_with_missing_bookmakers_key_has_no_markets(self) -> None:
        # chave bookmakers ausente (nao so vazia) tambem cai para markets=()
        body = json.dumps(
            [
                {
                    "id": "e1",
                    "commence_time": "2026-06-10T18:00:00Z",
                    "home_team": "A",
                    "away_team": "B",
                }
            ]
        )
        events = fetch_odds("s", api_key="k", http_get=_stub_http_get(body))
        assert events[0].markets == ()

    @pytest.mark.parametrize("api_key", ["", None])
    def test_missing_api_key_raises(self, api_key: str | None) -> None:
        with pytest.raises(ValueError, match="ODDS_API_KEY"):
            fetch_odds("s", api_key=api_key, http_get=_stub_http_get("[]"))  # type: ignore[arg-type]

    def test_malformed_json_raises_value_error(self) -> None:
        with pytest.raises(ValueError):
            fetch_odds("s", api_key="k", http_get=_stub_http_get("{not valid json"))

    def test_non_list_payload_raises_value_error(self) -> None:
        # the-odds-api retorna erro como objeto {message:...}; nao e lista de eventos
        body = json.dumps({"message": "Unknown sport"})
        with pytest.raises(ValueError):
            fetch_odds("s", api_key="k", http_get=_stub_http_get(body))

    @pytest.mark.parametrize("missing", ["id", "home_team", "away_team", "commence_time"])
    def test_event_missing_required_field_raises_value_error(self, missing: str) -> None:
        # schema drift / registro parcial: campo obrigatorio ausente -> ValueError
        # claro (nao KeyError cru escapando ate a CLI como traceback).
        event = {
            "id": "e1",
            "commence_time": "t",
            "home_team": "A",
            "away_team": "B",
            "bookmakers": [],
        }
        del event[missing]
        with pytest.raises(ValueError):
            fetch_odds("s", api_key="k", http_get=_stub_http_get(json.dumps([event])))

    def test_non_dict_event_raises_value_error(self) -> None:
        # elemento que nao e objeto (ex: string) -> ValueError, nao AttributeError
        with pytest.raises(ValueError):
            fetch_odds("s", api_key="k", http_get=_stub_http_get(json.dumps(["nao-e-dict"])))

    def test_outcome_missing_price_raises_value_error(self) -> None:
        body = json.dumps(
            [
                {
                    "id": "e1",
                    "commence_time": "t",
                    "home_team": "A",
                    "away_team": "B",
                    "bookmakers": [
                        {"key": "bk", "markets": [{"key": "h2h", "outcomes": [{"name": "A"}]}]}
                    ],
                }
            ]
        )
        with pytest.raises(ValueError):
            fetch_odds("s", api_key="k", http_get=_stub_http_get(body))


class TestMarketOverround:
    def test_overround_positive_for_market_with_vig(self) -> None:
        events = fetch_odds("s", api_key="k", http_get=_stub_http_get(_ONE_EVENT_H2H))
        market = events[0].markets[0]
        # 1/1.91 + 1/1.95 - 1 > 0 (a casa embute margem)
        assert market_overround(market) > 0.0

    def test_overround_matches_core_ev_on_prices(self) -> None:
        market = MarketOdds(
            key="h2h",
            outcomes=(OutcomeOdds(name="A", price=1.91), OutcomeOdds(name="B", price=1.95)),
        )
        assert market_overround(market) == pytest.approx(overround([1.91, 1.95]))

    def test_fair_market_overround_is_zero(self) -> None:
        # mercado justo (vias somam exatamente 100%): 2.0/2.0 -> overround 0
        market = MarketOdds(
            key="h2h",
            outcomes=(OutcomeOdds(name="A", price=2.0), OutcomeOdds(name="B", price=2.0)),
        )
        assert market_overround(market) == pytest.approx(0.0)

    def test_three_way_market_overround(self) -> None:
        market = MarketOdds(
            key="h2h",
            outcomes=(
                OutcomeOdds(name="A", price=2.5),
                OutcomeOdds(name="X", price=3.2),
                OutcomeOdds(name="B", price=2.9),
            ),
        )
        assert market_overround(market) == pytest.approx(overround([2.5, 3.2, 2.9]))
