"""A subscriber that raises a domain error never reaches the event publisher."""

from __future__ import annotations

import pytest

from apps.core.events.bus import DomainError, EventBus
from apps.promotions.grants import ClaimError
from apps.wallet.services import WalletError


class Unexpected(Exception):
    """Unexpected used by these tests."""


@pytest.mark.parametrize("error", [DomainError, WalletError, ClaimError])
def test_domain_errors_are_isolated_from_the_publisher(error):
    """Domain errors are isolated from the publisher."""
    bus = EventBus()
    seen: list[str] = []

    def broken(_data):
        raise error("refused")

    def healthy(_data):
        seen.append("ran")

    bus.subscribe("sample.event", broken)
    bus.subscribe("sample.event", healthy)

    try:
        bus.publish("sample.event", {})
    finally:
        bus.clear_handlers("sample.event")

    assert seen == ["ran"]


def test_unexpected_errors_still_surface():
    """Unexpected errors still surface."""
    bus = EventBus()

    def broken(_data):
        raise Unexpected("bug")

    bus.subscribe("sample.event", broken)

    try:
        with pytest.raises(Unexpected):
            bus.publish("sample.event", {})
    finally:
        bus.clear_handlers("sample.event")
