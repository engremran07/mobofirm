"""Public wallet pages: authorization, IDOR, forms, filters, the balance chip."""

from __future__ import annotations

from typing import Any

import pytest
from django.template import Context, Template
from django.test import Client, RequestFactory
from django.urls import reverse

from apps.wallet import registry as wallet_registry
from apps.wallet import services
from apps.wallet.models import LedgerEntry, LedgerReason, TopUpRequest

pytestmark = pytest.mark.django_db

PAGES = (
    "wallet:dashboard",
    "wallet:ledger",
    "wallet:earn",
    "wallet:spend",
    "wallet:topup",
    "wallet:payouts",
)


def signed_in(user: Any) -> Client:
    """Return signed in."""
    client = Client()
    client.force_login(user)
    return client


@pytest.mark.parametrize("name", PAGES)
def test_pages_require_sign_in(client: Client, name: str) -> None:
    """Pages require sign in."""
    response = client.get(reverse(name))

    assert response.status_code == 302
    assert "/login" in response["Location"]


@pytest.mark.parametrize("name", PAGES)
def test_signed_in_users_can_open_every_page(user: Any, name: str) -> None:
    """Signed in users can open every page."""
    response = signed_in(user).get(reverse(name))

    assert response.status_code == 200
    assert b"Credits are an internal currency" in response.content or name in (
        "wallet:dashboard",
        "wallet:ledger",
        "wallet:earn",
        "wallet:spend",
    )


def test_dashboard_shows_balance_and_recent_activity(user: Any) -> None:
    """Dashboard shows balance and recent activity."""
    services.credit(user, 120, reason=LedgerReason.TOPUP, key="seed")
    services.lock_escrow(user, 20, key="hold:1")

    html = signed_in(user).get(reverse("wallet:dashboard")).content.decode()

    assert ">100<" in html  # available
    assert ">20<" in html  # held
    assert "Top-up" in html


def test_ledger_only_shows_the_users_own_entries(user: Any, other: Any) -> None:
    """Ledger only shows the users own entries."""
    services.credit(user, 11, reason=LedgerReason.TOPUP, key="mine")
    services.credit(other, 987, reason=LedgerReason.TOPUP, key="theirs")

    html = signed_in(user).get(reverse("wallet:ledger")).content.decode()

    assert "+11" in html
    assert "987" not in html


def test_ledger_filters_and_paginates(user: Any) -> None:
    """Ledger filters and paginates."""
    for number in range(25):
        services.credit(user, 1, reason=LedgerReason.TOPUP, key=f"c:{number}")
    services.debit(user, 3, reason=LedgerReason.SPEND, key="d:1")
    client = signed_in(user)

    first = client.get(reverse("wallet:ledger"))
    second = client.get(reverse("wallet:ledger"), {"page": 2})
    debits = client.get(reverse("wallet:ledger"), {"direction": "debit"})

    assert first.context["page_obj"].paginator.num_pages == 2
    assert len(second.context["page_obj"].object_list) == 6
    assert [e.direction for e in debits.context["page_obj"].object_list] == ["debit"]


def test_ledger_htmx_request_returns_only_the_results_partial(user: Any) -> None:
    """Ledger HTMX request returns only the results partial."""
    services.credit(user, 5, reason=LedgerReason.TOPUP, key="x")

    response = signed_in(user).get(reverse("wallet:ledger"), HTTP_HX_REQUEST="true")

    assert b"<html" not in response.content
    assert b"+5" in response.content


def test_earn_page_lists_live_rules_and_hides_disabled_ones(
    user: Any, rule: Any
) -> None:
    """Earn page lists live rules and hides disabled ones."""
    client = signed_in(user)
    assert b"Test contribution" in client.get(reverse("wallet:earn")).content

    rule.enabled = False
    rule.save()
    assert b"Test contribution" not in client.get(reverse("wallet:earn")).content


def test_registered_earn_methods_link_to_their_owner_routes(user: Any) -> None:
    """Registered earn methods link to their owner routes."""
    services.sync_registry()

    response = signed_in(user).get(reverse("wallet:earn"))
    methods = {method.rule.event_key: method for method in response.context["rules"]}

    for event in wallet_registry.reward_events().values():
        if event.url_name:
            assert methods[event.key].url == reverse(event.url_name)


def test_spend_page_lists_enabled_prices(user: Any) -> None:
    """Spend page lists enabled prices."""
    services.sync_registry()

    html = signed_in(user).get(reverse("wallet:spend")).content.decode()

    assert "Test package" in html and "40 credits" in html


def test_spend_methods_link_to_their_owner_routes(user: Any) -> None:
    """Spend methods link to their owner routes."""
    services.sync_registry()

    response = signed_in(user).get(reverse("wallet:spend"))
    prices = {price["sink_key"]: price for price in response.context["prices"]}

    for sink in wallet_registry.spend_sinks().values():
        price = prices[sink.key]
        assert sink.url_name
        assert price["url"] == reverse(sink.url_name)
        assert (
            f'<a href="{price["url"]}">{price["label"]}</a>'
            in response.content.decode()
        )


def test_topup_post_creates_a_request_and_redirects(user: Any) -> None:
    """Topup post creates a request and redirects."""
    client = signed_in(user)

    response = client.post(reverse("wallet:topup"), {"credits": "100"})

    assert response.status_code == 302
    assert TopUpRequest.objects.filter(user=user, credits=100).count() == 1
    assert b"Top-up #" in client.get(reverse("wallet:topup")).content


def test_topup_validation_errors_stay_on_the_form(user: Any) -> None:
    """Topup validation errors stay on the form."""
    response = signed_in(user).post(reverse("wallet:topup"), {"credits": "1"})

    assert response.status_code == 200
    assert b"Top up between" in response.content
    assert not TopUpRequest.objects.exists()


def test_unverified_users_cannot_request_topups(make_user: Any) -> None:
    """Unverified users cannot request topups."""
    unverified = make_user("unverified", verified=False)

    response = signed_in(unverified).post(reverse("wallet:topup"), {"credits": "100"})

    assert response.status_code == 302
    assert not TopUpRequest.objects.exists()


def test_unverified_users_cannot_cancel_topups_either(user: Any) -> None:
    """Unverified users cannot cancel topups either."""
    pending = services.request_topup(user, 100)
    user.email_verified_at = None
    user.save(update_fields=["email_verified_at"])

    response = signed_in(user).post(reverse("wallet:cancel_topup", args=[pending.pk]))

    assert response.status_code == 302
    pending.refresh_from_db()
    assert pending.status == TopUpRequest.Status.PENDING


def test_topup_post_needs_the_csrf_token(user: Any) -> None:
    """Topup post needs the CSRF token."""
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)

    assert client.post(reverse("wallet:topup"), {"credits": "100"}).status_code == 403


def test_cancelling_your_own_topup_works_and_someone_elses_is_a_404(
    user: Any, other: Any
) -> None:
    """Cancelling your own topup works and someone elses is a 404."""
    mine = services.request_topup(user, 100)
    theirs = services.request_topup(other, 100)
    client = signed_in(user)

    forbidden = client.post(reverse("wallet:cancel_topup", args=[theirs.pk]))
    done = client.post(reverse("wallet:cancel_topup", args=[mine.pk]))

    assert forbidden.status_code == 404
    assert done.status_code == 302
    mine.refresh_from_db()
    theirs.refresh_from_db()
    assert mine.status == TopUpRequest.Status.CANCELLED
    assert theirs.status == TopUpRequest.Status.PENDING
    assert client.get(reverse("wallet:cancel_topup", args=[mine.pk])).status_code == 405


def test_payout_page_requests_a_payout_and_reports_the_withdrawable_limit(
    user: Any,
) -> None:
    """Payout page requests a payout and reports the withdrawable limit."""
    services.credit(user, 600, reason=LedgerReason.EARNING, key="sale")
    client = signed_in(user)

    too_much = client.post(
        reverse("wallet:payouts"),
        {"credits": "700", "method": "bank", "destination": "DE00"},
    )
    ok = client.post(
        reverse("wallet:payouts"),
        {"credits": "600", "method": "bank", "destination": "DE00"},
    )

    assert b"You can withdraw up to 600" in too_much.content
    assert ok.status_code == 302
    assert LedgerEntry.objects.filter(reason=LedgerReason.PAYOUT).count() == 1


def test_balance_chip_renders_for_signed_in_users_only(user: Any) -> None:
    """Balance chip renders for signed in users only."""
    services.credit(user, 42, reason=LedgerReason.TOPUP, key="chip")
    template = Template("{% load wallet_tags %}{% wallet_balance_chip %}")
    request = RequestFactory().get("/")

    request.user = user
    shown = template.render(Context({"request": request})).strip()
    from django.contrib.auth.models import AnonymousUser

    request.user = AnonymousUser()
    hidden = template.render(Context({"request": request})).strip()

    assert "42 credits" in shown
    assert hidden == ""


def test_pages_return_404_when_the_registry_flag_is_off(user: Any) -> None:
    """Pages return 404 when the registry flag is off."""
    from apps.core.models import AppRegistry

    app_registry = AppRegistry.get_solo()
    app_registry.wallet_enabled = False
    app_registry.save()

    assert signed_in(user).get(reverse("wallet:dashboard")).status_code == 404
