"""Verify browser countdown behavior for gated firmware downloads."""

from __future__ import annotations

import pytest
from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import expect

from apps.firmwares.models import (
    Brand,
    FirmwareSourceType,
    Model,
    OfficialFirmware,
)
from tests.frontend.browser_support import chromium, collect_console, record_page_errors


@pytest.mark.django_db(transaction=True)
@override_settings(
    FIRMWARE_DOWNLOAD_GATE_ENABLED=True,
    FIRMWARE_DOWNLOAD_COUNTDOWN_SECONDS=30,
    FIRMWARE_DOWNLOAD_AD_GATE_ENABLED=False,
    FIRMWARE_DOWNLOAD_REQUIRE_LOGIN=False,
    DEBUG=True,
)
def test_download_countdown_pauses_when_tab_is_hidden(live_server):
    """Pause the countdown while hidden and resume it without layout overflow."""
    brand = Brand.objects.create(name="Timer Brand", slug="timer-brand")
    model = Model.objects.create(
        brand=brand, name="Timer Phone", slug="timer-phone", model_code="TM-1"
    )
    firmware = OfficialFirmware.objects.create(
        original_file_name="timer-firmware.zip",
        source_type=FirmwareSourceType.EXTERNAL,
        external_url="https://downloads.example.test/timer-firmware.zip",
        file_size=1024,
        brand=brand,
        model=model,
        is_verified=True,
    )
    url = reverse(
        "firmwares:firmware_download",
        kwargs={"firmware_type": "official", "firmware_id": firmware.pk},
    )
    page_errors: list[str] = []
    page_warnings: list[str] = []

    with chromium() as browser:
        page = browser.new_page(viewport={"width": 360, "height": 800})
        collect_console(page, page_errors, page_warnings)
        record_page_errors(page, page_errors)
        page.goto(f"{live_server.url}{url}", wait_until="networkidle", timeout=15_000)

        timer = page.locator("[data-download-countdown]")
        status = page.locator("[data-countdown-status]")
        expect(timer).to_be_visible()
        expect(status).to_contain_text("running")
        expect(
            page.get_by_role("link", name="Driver sources for this device")
        ).to_have_attribute(
            "href",
            f"{reverse('firmwares:driver_directory')}?brand={brand.slug}",
        )

        page.evaluate(
            """() => {
              Object.defineProperty(document, "visibilityState", {
                configurable: true,
                get: () => window.__timerVisibility,
              });
              window.__timerVisibility = "hidden";
              document.dispatchEvent(new Event("visibilitychange"));
            }"""
        )
        expect(status).to_contain_text("paused")
        remaining = timer.get_attribute("data-remaining-seconds")
        assert remaining is not None
        paused_remaining = int(remaining)

        page.wait_for_timeout(1300)
        remaining = timer.get_attribute("data-remaining-seconds")
        assert remaining is not None
        assert int(remaining) == paused_remaining

        page.evaluate(
            """() => {
              window.__timerVisibility = "visible";
              document.dispatchEvent(new Event("visibilitychange"));
            }"""
        )
        expect(status).to_contain_text("running")
        page.wait_for_timeout(1300)
        remaining = timer.get_attribute("data-remaining-seconds")
        assert remaining is not None
        assert int(remaining) < paused_remaining

        for width in (360, 1280):
            page.set_viewport_size({"width": width, "height": 900})
            dimensions = page.evaluate(
                "() => ({viewport: document.documentElement.clientWidth, "
                "document: document.documentElement.scrollWidth})"
            )
            assert dimensions["document"] <= dimensions["viewport"] + 1

        assert not page_errors
        assert not page_warnings


@pytest.mark.django_db(transaction=True)
@override_settings(
    FIRMWARE_DOWNLOAD_GATE_ENABLED=True,
    FIRMWARE_DOWNLOAD_COUNTDOWN_SECONDS=30,
    FIRMWARE_DOWNLOAD_AD_GATE_ENABLED=False,
    FIRMWARE_DOWNLOAD_REQUIRE_LOGIN=False,
    DEBUG=True,
)
def test_expired_timer_stops_retrying_and_explains_recovery(live_server):
    """Stop repeated timer requests after an expired download token."""
    brand = Brand.objects.create(name="Expired Timer Brand", slug="expired-timer-brand")
    model = Model.objects.create(
        brand=brand, name="Expired Timer Phone", slug="expired-timer-phone"
    )
    firmware = OfficialFirmware.objects.create(
        original_file_name="expired-timer-firmware.zip",
        source_type=FirmwareSourceType.EXTERNAL,
        external_url="https://downloads.example.test/expired-timer-firmware.zip",
        file_size=1024,
        brand=brand,
        model=model,
        is_verified=True,
    )
    url = reverse(
        "firmwares:firmware_download",
        kwargs={"firmware_type": "official", "firmware_id": firmware.pk},
    )
    timer_requests = 0

    def expire_timer(route):
        nonlocal timer_requests
        timer_requests += 1
        route.fulfill(
            status=410,
            content_type="application/json",
            body='{"ok": false, "error": "Download token is unavailable."}',
        )

    with chromium() as browser:
        page = browser.new_page(viewport={"width": 360, "height": 800})
        page.route("**/download/timer/", expire_timer)
        page.goto(f"{live_server.url}{url}", wait_until="networkidle", timeout=15_000)

        status = page.locator("[data-countdown-status]")
        expect(status).to_contain_text("session expired")
        expect(status).to_contain_text("Reload this page")
        expect(page.locator("[data-download-start]")).to_be_disabled()
        page.wait_for_timeout(2200)
        assert timer_requests == 1
