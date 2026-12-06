from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from django.test import override_settings
from playwright.sync_api import Browser, Page, expect, sync_playwright
from playwright.sync_api import Error as PlaywrightError


@contextmanager
def chromium() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except PlaywrightError as error:
            pytest.fail(
                "Chromium is required for frontend checks. Install it with "
                f"`.venv\\Scripts\\python.exe -m playwright install chromium`.\n{error}"
            )
        try:
            yield browser
        finally:
            browser.close()


@pytest.mark.django_db(transaction=True)
@override_settings(PWA_ENABLED=True)
def test_public_shell_registers_worker_and_shows_public_offline_fallback(live_server):
    browser_failures: list[str] = []
    with chromium() as browser:
        page: Page = browser.new_page()
        page.on(
            "console",
            lambda message: (
                browser_failures.append(message.text)
                if message.type in {"error", "warning"}
                else None
            ),
        )
        page.on("pageerror", lambda error: browser_failures.append(str(error)))
        response = page.goto(f"{live_server.url}/", wait_until="load")

        assert response is not None and response.status == 200
        expect(page.locator('link[rel="manifest"]')).to_have_attribute(
            "href", "/manifest.webmanifest"
        )
        page.wait_for_function(
            "() => navigator.serviceWorker && navigator.serviceWorker.controller",
            timeout=10_000,
        )
        cached_paths = page.evaluate(
            """async () => {
                const names = await caches.keys();
                const owned = names.filter(name => name.startsWith("mobofirm-static-"));
                return (await Promise.all(owned.map(async name => {
                    const cache = await caches.open(name);
                    return (await cache.keys()).map(request => new URL(request.url).pathname);
                }))).flat();
            }"""
        )
        assert cached_paths
        assert all(
            path.startswith(("/static/build/", "/static/core/pwa/"))
            or path == "/offline/"
            for path in cached_paths
        )

        page.context.set_offline(True)
        for width in (360, 1280):
            page.set_viewport_size({"width": width, "height": 900})
            offline_response = page.goto(
                f"{live_server.url}/offline-check/", wait_until="domcontentloaded"
            )
            assert offline_response is not None and offline_response.status == 200
            expect(page.get_by_role("heading", name="You're offline")).to_be_visible()
            dimensions = page.evaluate(
                """() => ({
                    viewport: document.documentElement.clientWidth,
                    document: document.documentElement.scrollWidth
                })"""
            )
            assert dimensions["document"] <= dimensions["viewport"] + 1
    assert not browser_failures, "\n".join(browser_failures)


@pytest.mark.django_db(transaction=True)
def test_disabled_public_shell_unregisters_worker_and_clears_owned_caches(live_server):
    with chromium() as browser:
        page: Page = browser.new_page()
        with override_settings(PWA_ENABLED=True):
            response = page.goto(f"{live_server.url}/", wait_until="load")
            assert response is not None and response.status == 200
            page.wait_for_function(
                "() => navigator.serviceWorker && navigator.serviceWorker.controller",
                timeout=10_000,
            )
            existing_caches = page.evaluate(
                """async () => (await caches.keys()).filter(
                    name => name.startsWith("mobofirm-static-")
                )"""
            )
            assert existing_caches

        with override_settings(PWA_ENABLED=False):
            response = page.reload(wait_until="load")
            assert response is not None and response.status == 200
            expect(page.locator('link[rel="manifest"]')).to_have_count(0)
            page.evaluate(
                """() => {
                    const state = window.__pwaCleanup = {complete: false, error: ""};
                    const check = async () => {
                        const registrations = await navigator.serviceWorker.getRegistrations();
                        const ownedCaches = (await caches.keys()).filter(
                            name => name.startsWith("mobofirm-static-")
                        );
                        state.complete = registrations.length === 0 && ownedCaches.length === 0;
                        if (state.complete) clearInterval(interval);
                    };
                    const interval = setInterval(() => {
                        check().catch(error => {
                            state.error = String(error);
                            clearInterval(interval);
                        });
                    }, 100);
                    check().catch(error => {
                        state.error = String(error);
                        clearInterval(interval);
                    });
                }"""
            )
            page.wait_for_function(
                "() => window.__pwaCleanup?.complete || Boolean(window.__pwaCleanup?.error)",
                timeout=15_000,
            )
            cleanup = page.evaluate("() => window.__pwaCleanup")
            assert cleanup["complete"], cleanup["error"]
            remaining_caches = page.evaluate(
                """async () => (await caches.keys()).filter(
                    name => name.startsWith("mobofirm-static-")
                )"""
            )
            registrations = page.evaluate(
                """async () => (await navigator.serviceWorker.getRegistrations()).map(
                    registration => ({
                        scope: registration.scope,
                        script: registration.active?.scriptURL,
                        state: registration.active?.state
                    })
                )"""
            )
            assert remaining_caches == [], (
                f"Owned caches remain after unregistering {registrations!r}: "
                f"{remaining_caches!r}"
            )
