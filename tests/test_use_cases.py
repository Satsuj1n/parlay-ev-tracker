"""Testes do caso de uso settle_parsed_bets (separa/liquida)."""

from datetime import datetime

import pytest

from parlay_ev_tracker.core.use_cases import settle_parsed_bets
from parlay_ev_tracker.domain.models import Bet, BetStatus, Leg, Outcome, ParsedBet

pytestmark = pytest.mark.unit


def _parsed(odds, outcomes, stake: float = 10.0) -> ParsedBet:
    legs = tuple(Leg(market="m", selection="s", odds=o) for o in odds)
    bet = Bet(legs=legs, stake=stake, placed_at=datetime(2026, 6, 5))
    return ParsedBet(bet=bet, outcomes=tuple(outcomes))


class TestSettleParsedBets:
    def test_settles_resolved_bet(self) -> None:
        parsed = [_parsed([2.0, 3.0], [Outcome.WIN, Outcome.WIN])]
        settled, pending = settle_parsed_bets(parsed)
        assert len(settled) == 1
        assert pending == []
        assert settled[0].result.status is BetStatus.WIN
        assert settled[0].result.payout == pytest.approx(60.0)

    def test_pending_bet_is_separated_not_settled(self) -> None:
        parsed = [_parsed([2.0, 3.0], [Outcome.WIN, Outcome.PENDING])]
        settled, pending = settle_parsed_bets(parsed)
        assert settled == []
        assert len(pending) == 1

    def test_mixed_batch_splits_correctly(self) -> None:
        parsed = [
            _parsed([2.0, 3.0], [Outcome.WIN, Outcome.WIN]),  # settled WIN
            _parsed([2.0], [Outcome.PENDING]),  # pending
            _parsed([2.0, 2.0], [Outcome.WIN, Outcome.LOSE]),  # settled LOSE
        ]
        settled, pending = settle_parsed_bets(parsed)
        assert len(settled) == 2
        assert len(pending) == 1
        assert [s.result.status for s in settled] == [BetStatus.WIN, BetStatus.LOSE]

    def test_empty_returns_two_empty_lists(self) -> None:
        settled, pending = settle_parsed_bets([])
        assert settled == []
        assert pending == []
