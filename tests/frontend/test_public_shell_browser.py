from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from allauth.account.models import EmailAddress
from django.conf import settings
from django.template.loader import render_to_string
from django.test import Client
from django.urls import reverse
from playwright.sync_api import Browser, BrowserContext, Page, expect, sync_playwright
from playwright.sync_api import Error as PlaywrightError

from apps.devices.models import Device
from apps.devices.services import hash_browser_key
from apps.firmwares.models import Brand, Model
from apps.users.models import CustomUser
from tests.frontend.browser_support import dismiss_dialogs

PUBLIC_ROUTES = (
    "home",
    "firmwares:browse",
    "firmwares:brand_list",
    "firmwares:chipset_list",
    "firmwares:flashing_tools",
    "firmwares:flashing_guides",
    "firmwares:universal_search",
    "blog:post_list",
    "search:results",
    "tags:list",
    "users:account_login",
    "users:account_signup",
    "account_reset_password",
    "pages:index",
)
WIDTHS = (360, 390, 768, 820, 1024, 1365)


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


def _watch(page: Page, failures: list[str]) -> None:
    def on_console(message) -> None:
        if message.type in {"error", "warning"} and not message.text.startswith(
            "Failed to load resource:"
        ):
            failures.append(f"console {message.type}: {message.text}")

    page.on("console", on_console)
    page.on("pageerror", lambda error: failures.append(f"page error: {error}"))


def _ready(page: Page) -> None:
    page.wait_for_function("() => Boolean(window.htmx && window.Alpine)", timeout=5_000)


def _overflow(page: Page) -> dict[str, int]:
    return page.evaluate(
        """() => ({
            viewport: document.documentElement.clientWidth,
            document: document.documentElement.scrollWidth
        })"""
    )


@pytest.mark.django_db(transaction=True)
def test_shared_htmx_runtime_is_v4_and_blocks_inline_expression_handlers(live_server):
    failures: list[str] = []
    with chromium() as browser:
        page = browser.new_page()
        _watch(page, failures)
        page.goto(f"{live_server.url}/", wait_until="load")
        _ready(page)
        result = page.evaluate(
            """() => {
                window.inlineExpressionRan = false;
                const button = document.createElement("button");
                button.setAttribute("hx-on:click", "window.inlineExpressionRan = true");
                document.body.append(button);
                htmx.process(button);
                button.click();
                button.remove();
                return {version: htmx.version, ran: window.inlineExpressionRan};
            }"""
        )
        assert result == {"version": "4.0.2", "ran": False}
    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_document_direction_follows_the_requested_bidi_language(live_server):
    """An Arabic browser preference sets RTL direction on the document."""
    with chromium() as browser:
        context = browser.new_context(extra_http_headers={"Accept-Language": "ar"})
        page = context.new_page()
        page.goto(f"{live_server.url}/", wait_until="load")

        expect(page.locator("html")).to_have_attribute("lang", "ar")
        expect(page.locator("html")).to_have_attribute("dir", "rtl")
        context.close()


@pytest.mark.django_db(transaction=True)
def test_public_routes_have_no_console_or_csp_errors_or_horizontal_overflow(
    live_server,
):
    failures: list[str] = []
    with chromium() as browser:
        page = browser.new_page()
        _watch(page, failures)
        for width in WIDTHS:
            page.set_viewport_size({"width": width, "height": 900})
            for route in PUBLIC_ROUTES:
                url = f"{live_server.url}{reverse(route)}"
                response = page.goto(url, wait_until="load", timeout=15_000)
                label = f"{route} at {width}px"
                if response is None or response.status >= 400:
                    failures.append(f"{label}: HTTP {response and response.status}")
                    continue
                _ready(page)
                dimensions = _overflow(page)
                if dimensions["document"] > dimensions["viewport"] + 1:
                    failures.append(f"{label}: horizontal overflow {dimensions}")
        page.goto(f"{live_server.url}/no-such-page/", wait_until="load")
        assert page.locator("h1").inner_text() == "This page is unavailable."
        assert page.locator(".error-card").is_visible()
        assert page.locator(".error-card").evaluate(
            "element => getComputedStyle(element).borderRadius !== '0px'"
        )

    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_home_bento_navigation_remains_visible_without_narrow_overflow(live_server):
    for index in range(75):
        Brand.objects.create(
            name=f"Preview {index:02}",
            slug=f"preview-{index:02}",
            is_featured=index < 20,
        )

    with chromium() as browser:
        page = browser.new_page()
        for width in (360, 768, 1365):
            page.set_viewport_size({"width": width, "height": 900})
            response = page.goto(f"{live_server.url}/", wait_until="load")

            assert response is not None and response.status == 200
            expect(page.locator(".home-bento")).to_be_visible()
            expect(
                page.get_by_role("link", name="Request a missing model or firmware")
            ).to_have_attribute("href", reverse("firmwares:requests_hub"))
            expect(
                page.get_by_role("link", name="Request a guide or article")
            ).to_have_attribute("href", reverse("blog:request_create"))
            expect(
                page.get_by_text("Showing the first 60 of 75 brands.")
            ).to_be_visible()
            expect(
                page.locator(
                    'section[aria-labelledby="all-brands-title"] .card-ui--brand-tile'
                )
            ).to_have_count(60)
            expect(page.get_by_role("link", name="View directory")).to_have_attribute(
                "href", reverse("firmwares:brand_list")
            )
            assert _overflow(page)["document"] <= width + 1


@pytest.mark.django_db(transaction=True)
def test_public_keyboard_shortcut_focuses_search_without_a_command_palette(live_server):
    with chromium() as browser:
        page = browser.new_page()
        page.goto(f"{live_server.url}/", wait_until="load")
        _ready(page)
        search = page.locator("#home-search")

        assert not page.locator("[data-command-palette-open]").count()
        assert not page.locator(".site-header [role='combobox']").count()
        page.keyboard.press("Control+k")
        expect(search).to_be_focused()


@pytest.mark.django_db(transaction=True)
def test_public_entry_pages_pass_axe_wcag_a_and_aa(live_server):
    axe_script = (
        Path(__file__).resolve().parents[2] / "node_modules" / "axe-core" / "axe.min.js"
    )
    assert axe_script.is_file(), "Install npm dependencies before browser checks."
    failures: list[str] = []

    with chromium() as browser:
        page = browser.new_page()
        page.route(
            "**/__test-assets/axe.min.js",
            lambda route: route.fulfill(
                status=200,
                content_type="application/javascript",
                path=str(axe_script),
            ),
        )
        for route in ("home", "firmwares:library_hub", "users:account_login"):
            response = page.goto(
                f"{live_server.url}{reverse(route)}", wait_until="load"
            )
            assert response is not None and response.status == 200, route
            page.add_script_tag(url=f"{live_server.url}/__test-assets/axe.min.js")
            violations = page.evaluate(
                """async () => {
                    const { violations } = await axe.run(document, {
                        runOnly: {
                            type: "tag",
                            values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
                        }
                    });
                    return violations.map(({ id, nodes }) =>
                        `${id}: ${nodes.map(({ target }) => target.join(", ")).join("; ")}`
                    );
                }"""
            )
            failures.extend(f"{route}: {violation}" for violation in violations)

    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_theme_switch_displays_only_the_matching_site_logo(live_server):
    """Only the logo variant matching the active theme is displayed."""
    with chromium() as browser:
        page = browser.new_page()
        page.goto(f"{live_server.url}/", wait_until="load")
        page.evaluate(
            """() => {
                const brand = document.querySelector(".site-brand");
                for (const name of ["site-logo-light", "site-logo-dark"]) {
                    const image = document.createElement("img");
                    image.className = name;
                    image.alt = "";
                    image.width = 32;
                    image.height = 32;
                    brand.prepend(image);
                }
                document.documentElement.dataset.bsTheme = "light";
            }"""
        )
        assert page.evaluate(
            """() => ["site-logo-light", "site-logo-dark"].map(name =>
                getComputedStyle(document.querySelector(`.${name}`)).display !== "none"
            )"""
        ) == [True, False]

        page.evaluate('document.documentElement.dataset.bsTheme = "dark"')
        assert page.evaluate(
            """() => ["site-logo-light", "site-logo-dark"].map(name =>
                getComputedStyle(document.querySelector(`.${name}`)).display !== "none"
            )"""
        ) == [False, True]


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", (992, 1024, 1280, 1365))
def test_header_uses_one_row_without_overlap_at_desktop_widths(live_server, width):
    with chromium() as browser:
        page = browser.new_page(viewport={"width": width, "height": 800})
        page.goto(f"{live_server.url}/", wait_until="load")
        _ready(page)

        nav = page.locator("#primary-navigation")
        assert nav.is_visible()
        assert not page.locator(".site-header [role='combobox']").count()
        for label in ("Firmware", "Tools & Guides", "Journal", "Community", "Pricing"):
            assert nav.get_by_role("link", name=label).is_visible()
        top_level = nav.locator(":scope > .nav-item, :scope > .site-nav-link")
        boxes = top_level.evaluate_all(
            """items => items
                .map(item => {
                    const rect = item.getBoundingClientRect();
                    return {y: rect.y, height: rect.height};
                })
                .filter(box => box.height > 0)"""
        )
        assert len(boxes) == 5
        assert max(box["y"] for box in boxes) - min(box["y"] for box in boxes) <= 4
        assert page.locator(".site-header").evaluate(
            "element => element.getBoundingClientRect().height <= 65"
        )
        assert not page.locator("button[aria-label='Toggle navigation']").is_visible()
        assert _overflow(page)["document"] <= width + 1


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", (390, 1365))
def test_header_hides_on_down_scroll_and_returns_on_up_scroll(live_server, width):
    failures: list[str] = []
    with chromium() as browser:
        page = browser.new_page(viewport={"width": width, "height": 800})
        _watch(page, failures)
        page.goto(f"{live_server.url}/", wait_until="load")
        _ready(page)
        header = page.locator(".site-header")
        max_scroll = page.evaluate(
            "() => document.documentElement.scrollHeight - window.innerHeight"
        )
        assert max_scroll > 120

        page.evaluate("window.scrollTo(0, Math.min(320, document.body.scrollHeight))")
        page.wait_for_function(
            "() => document.querySelector('.site-header')?.dataset.headerHidden === 'true'",
            timeout=5_000,
        )
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_function(
            "() => !document.querySelector('.site-header')?.hasAttribute('data-header-hidden')",
            timeout=5_000,
        )

        page.locator(".site-header .site-brand:visible").first.focus()
        page.evaluate("window.scrollTo(0, 160)")
        page.wait_for_function("() => window.scrollY >= 120", timeout=5_000)
        expect(header).not_to_have_attribute("data-header-hidden", "true")
    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_keyboard_navigation_skip_link_and_current_page_state(live_server):
    with chromium() as browser:
        page = browser.new_page(viewport={"width": 1365, "height": 900})
        page.goto(f"{live_server.url}{reverse('firmwares:brand_list')}")
        _ready(page)

        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.className") == "skip-link"
        page.keyboard.press("Enter")
        assert page.evaluate("document.activeElement.id") == "main-content"

        page.focus("body")
        reached: list[str] = []
        for _ in range(24):
            page.keyboard.press("Tab")
            reached.append(page.evaluate("document.activeElement.textContent.trim()"))
        assert {"Brands", "Chipsets", "Blog"} <= set(reached)
        current_navigation = page.locator("#primary-navigation [aria-current]")
        assert current_navigation.inner_text() == "Firmware"
        assert current_navigation.get_attribute("aria-current") == "location"

        page.set_viewport_size({"width": 390, "height": 844})
        toggle = page.get_by_role("button", name="Toggle navigation")
        toggle.focus()
        page.keyboard.press("Enter")
        assert toggle.get_attribute("aria-expanded") == "true"
        assert page.locator("#mobile-navigation").is_visible()
        page.keyboard.press("Escape")
        assert toggle.get_attribute("aria-expanded") == "false"


@pytest.mark.django_db(transaction=True)
def test_navigation_is_available_without_javascript(live_server):
    with chromium() as browser:
        context = browser.new_context(
            viewport={"width": 390, "height": 844}, java_script_enabled=False
        )
        page = context.new_page()
        page.goto(f"{live_server.url}/", wait_until="load")

        assert not page.locator(".mobile-nav-toggle").is_visible()
        mobile = page.locator("#mobile-navigation")
        firmware_group = mobile.locator("details").filter(has_text="Firmware")
        firmware_group.locator("summary").click()
        assert firmware_group.get_by_role("link", name="Brands").is_visible()
        assert mobile.get_by_text("Tools & Guides", exact=True).is_visible()
        groups = page.locator(".site-footer [data-footer-group]")
        expect(groups).to_have_count(3)
        assert groups.evaluate_all("items => items.every(item => item.open)")
        assert (
            page.locator(".site-footer")
            .get_by_role("link", name="Firmware catalogue")
            .is_visible()
        )


@pytest.mark.django_db(transaction=True)
def test_footer_groups_reduce_mobile_height_and_expand_on_desktop(
    live_server, tmp_path
):
    failures: list[str] = []
    with chromium() as browser:
        page = browser.new_page(viewport={"width": 360, "height": 800})
        _watch(page, failures)
        page.goto(f"{live_server.url}/", wait_until="load")
        _ready(page)
        consent_banner = page.locator(".consent-banner")
        if consent_banner.is_visible():
            consent_banner.get_by_role("button", name="Reject optional").click()
            expect(consent_banner).to_be_hidden()
        footer = page.locator(".site-footer")
        groups = footer.locator("[data-footer-group]")
        expect(groups).to_have_count(3)
        assert groups.evaluate_all("items => items.every(item => !item.open)")

        height = footer.evaluate(
            "element => Math.ceil(element.getBoundingClientRect().height)"
        )
        assert height <= 560, f"collapsed mobile footer is {height}px tall"
        assert _overflow(page)["document"] <= 361
        footer.screenshot(path=str(tmp_path / "footer-mobile.png"))

        first = groups.nth(0)
        first.locator("summary").focus()
        page.keyboard.press("Enter")
        expect(first).to_have_attribute("open", "")
        expect(first.get_by_role("link", name="Firmware catalogue")).to_be_visible()

        page.set_viewport_size({"width": 1365, "height": 900})
        assert groups.evaluate_all("items => items.every(item => item.open)")

        page.set_viewport_size({"width": 1024, "height": 768})
        assert groups.evaluate_all("items => items.every(item => !item.open)")
        tablet_height = footer.evaluate(
            "element => Math.ceil(element.getBoundingClientRect().height)"
        )
        assert tablet_height <= 460, f"compact tablet footer is {tablet_height}px tall"

        page.set_viewport_size({"width": 1365, "height": 900})
        assert groups.evaluate_all("items => items.every(item => item.open)")
        expect(footer.get_by_role("link", name="Firmware catalogue")).to_be_visible()
        desktop_height = footer.evaluate(
            "element => Math.ceil(element.getBoundingClientRect().height)"
        )
        assert desktop_height <= 500, (
            f"expanded desktop footer is {desktop_height}px tall"
        )
        footer.screenshot(path=str(tmp_path / "footer-desktop.png"))
    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_footer_reports_browser_navigation_load_time(live_server):
    failures: list[str] = []
    with chromium() as browser:
        page = browser.new_page(viewport={"width": 360, "height": 800})
        _watch(page, failures)
        page.goto(f"{live_server.url}/", wait_until="load")

        credit = page.locator(".site-footer__credit")
        expect(credit).to_contain_text(
            re.compile(r"2018-\d{4}, Made with .* by A3onis labs")
        )
        expect(credit.get_by_role("img", name="love")).to_be_visible()

        metric = page.locator("[data-page-load-duration]")
        expect(metric).to_have_text(re.compile(r"^\d+\.\d{4}s$"))
        expected = page.evaluate(
            """() => {
                const [navigation] = performance.getEntriesByType("navigation");
                return `${((navigation.loadEventEnd - navigation.startTime) / 1000).toFixed(4)}s`;
            }"""
        )
        assert metric.inner_text() == expected
        panel = page.locator("[data-page-performance]")
        summary = panel.locator("summary")
        expect(summary).to_contain_text("Load time:")
        assert not panel.evaluate("element => element.open")
        assert page.evaluate(
            """() => {
                const bar = document.querySelector(".site-footer__bar").getBoundingClientRect();
                const summary = document.querySelector(".site-footer__performance-summary").getBoundingClientRect();
                return Math.abs(
                    (summary.left + summary.width / 2) -
                    (bar.left + bar.width / 2)
                ) <= 1;
            }"""
        )
        assert not panel.locator(
            "[data-theme-toggle], [data-theme-set], [data-contrast-toggle]"
        ).count()

        summary.focus()
        page.keyboard.press("Enter")
        assert panel.evaluate("element => element.open")
        assert page.evaluate(
            """() => {
                const bar = document.querySelector(".site-footer__bar").getBoundingClientRect();
                const summary = document.querySelector(".site-footer__performance-summary").getBoundingClientRect();
                return Math.abs(
                    (summary.left + summary.width / 2) -
                    (bar.left + bar.width / 2)
                ) <= 1;
            }"""
        )
        metrics = page.locator("[data-page-performance-metric]")
        expect(metrics).to_have_count(12)
        assert metrics.evaluate_all(
            "items => items.every(item => item.textContent.trim() !== 'Measuring…')"
        )
        assert (
            page.locator('[data-page-performance-metric="full-load"]').inner_text()
            == expected
        )
        redirect = page.locator(
            '[data-page-performance-metric="redirect"]'
        ).inner_text()
        assert redirect in {"No redirect", "Unavailable"} or re.fullmatch(
            r"\d+\.\d{4}s", redirect
        )

        assert _overflow(page)["document"] <= 361
        page.set_viewport_size({"width": 1365, "height": 900})
        assert _overflow(page)["document"] <= 1366

        fallback_page = browser.new_page()
        _watch(fallback_page, failures)
        fallback_page.add_init_script(
            """Object.defineProperty(Performance.prototype, "getEntriesByType", {
                configurable: true,
                value: () => []
            });"""
        )
        fallback_page.goto(f"{live_server.url}/", wait_until="load")
        fallback_metric = fallback_page.locator("[data-page-load-duration]")
        expect(fallback_metric).to_have_text("Unavailable")
        expect(
            fallback_page.locator('[data-page-performance-metric="ttfb"]')
        ).to_have_text("Unavailable")

    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_theme_follows_system_preference_before_the_bundle_runs(live_server):
    with chromium() as browser:
        context = browser.new_context(color_scheme="dark")
        page = context.new_page()
        page.route("**/static/build/assets/site-*.js", lambda route: route.abort())
        page.goto(f"{live_server.url}/", wait_until="domcontentloaded")
        assert page.locator("html").get_attribute("data-bs-theme") == "dark"

        stored = browser.new_context(color_scheme="dark")
        stored.add_init_script("window.localStorage.setItem('mobofirm-theme', 'light')")
        stored_page = stored.new_page()
        stored_page.goto(f"{live_server.url}/", wait_until="load")
        assert stored_page.locator("html").get_attribute("data-bs-theme") == "light"


@pytest.mark.django_db(transaction=True)
def test_blocked_storage_does_not_break_the_frontend(live_server):
    failures: list[str] = []
    with chromium() as browser:
        context = browser.new_context()
        context.add_init_script(
            """
            const blocked = () => { throw new DOMException("blocked", "SecurityError"); };
            Storage.prototype.getItem = blocked;
            Storage.prototype.setItem = blocked;
            """
        )
        page = context.new_page()
        page.set_viewport_size({"width": 360, "height": 800})
        _watch(page, failures)
        page.goto(f"{live_server.url}/", wait_until="load")
        _ready(page)
        consent_banner = page.locator(".consent-banner")
        if consent_banner.is_visible():
            consent_banner.get_by_role("button", name="Reject optional").click()
        page.get_by_role("button", name="Toggle navigation").click()
        page.locator("#mobile-navigation button[data-theme-toggle]").click()
        assert page.locator("html").get_attribute("data-bs-theme") == "dark"
    assert not failures, failures


def _registration_state() -> tuple[str, str]:
    """Create a user with a pending browser-registration prompt (ORM, pre-browser)."""
    user = CustomUser.objects.create_user(
        username="shell-dialog-user",
        email="shell-dialog@example.com",
        password="Unusual-Pass-9042!",
    )
    EmailAddress.objects.create(
        user=user, email=user.email, primary=True, verified=True
    )
    browser_key = "shell-dialog-browser-profile-key-0123456789"
    device = Device.objects.create(
        user=user,
        browser_key_hash=hash_browser_key(browser_key),
        is_trusted=False,
        browser_family="Chrome",
        os_family="Windows",
        display_name="Windows device",
    )
    client = Client()
    client.force_login(user)
    session = client.session
    session["device_registration_prompt"] = {
        "device_name": device.display_name,
        "os_family": device.os_family,
        "active_devices": 0,
        "max_devices": 3,
    }
    session.save()
    return client.cookies[settings.SESSION_COOKIE_NAME].value, browser_key


def _registration_context(
    browser: Browser, live_server, state: tuple[str, str]
) -> BrowserContext:
    session_cookie, browser_key = state
    context = browser.new_context(viewport={"width": 1365, "height": 900})
    context.add_cookies(
        [
            {
                "name": settings.SESSION_COOKIE_NAME,
                "value": session_cookie,
                "url": live_server.url,
            },
            {"name": "mobofirm_device", "value": browser_key, "url": live_server.url},
        ]
    )
    return context


@pytest.mark.django_db(transaction=True)
def test_device_dialog_escape_closes_it_and_leaves_the_page_usable(live_server):
    failures: list[str] = []
    state = _registration_state()
    with chromium() as browser:
        context = _registration_context(browser, live_server, state)
        page = context.new_page()
        _watch(page, failures)
        page.goto(f"{live_server.url}{reverse('devices:my_devices')}")
        _ready(page)

        dialog = page.get_by_role("dialog", name="Register this device")
        assert dialog.is_visible()
        assert not page.locator(".device-registration-backdrop").count()
        assert dialog.evaluate("element => element.matches(':modal')")

        page.keyboard.press("Escape")
        assert not dialog.is_visible()

        page.get_by_role("link", name="Brands").first.click()
        page.wait_for_url("**/firmwares/brands/")
    assert not failures, failures


@pytest.mark.django_db(transaction=True)
def test_app_confirm_dialog_opens_cancels_and_closes_on_escape(live_server):
    markup = render_to_string(
        "components/confirm_dialog.html",
        {
            "dialog_id": "demo-confirm",
            "title": "Merge tags?",
            "message": "This cannot be undone.",
            "action": "/tags/merge/",
            "confirm_label": "Merge",
            "danger": True,
        },
    )
    with chromium() as browser:
        page = browser.new_page(viewport={"width": 1024, "height": 800})
        native: list[str] = []
        dismiss_dialogs(page, native)
        page.goto(f"{live_server.url}/", wait_until="load")
        _ready(page)
        page.evaluate(
            """markup => document.querySelector('main').insertAdjacentHTML(
                'beforeend',
                '<button type="button" id="open-demo" data-dialog-open="demo-confirm">Open</button>' + markup
            )""",
            markup,
        )
        dialog = page.locator("#demo-confirm")

        page.locator("#open-demo").click()
        expect(dialog).to_be_visible()
        assert dialog.evaluate("element => element.matches(':modal')")
        assert page.evaluate("document.activeElement.textContent.trim()") == "Cancel"

        page.keyboard.press("Escape")
        expect(dialog).not_to_be_visible()

        page.locator("#open-demo").click()
        dialog.get_by_role("button", name="Cancel").click()
        expect(dialog).not_to_be_visible()

        page.locator("#open-demo").click()
        page.mouse.click(4, 4)
        expect(dialog).to_be_visible()  # destructive dialogs ignore backdrop clicks
        page.keyboard.press("Escape")
        expect(dialog).not_to_be_visible()
        assert not native


@pytest.mark.django_db(transaction=True)
def test_home_search_autocomplete_is_keyboard_operable(live_server):
    brand = Brand.objects.create(name="Zephyrix", slug="zephyrix")
    Model.objects.create(
        brand=brand, name="Zephyrix Nova 5", slug="zephyrix-nova-5", model_code="ZX-5"
    )
    failures: list[str] = []
    with chromium() as browser:
        page = browser.new_page(viewport={"width": 1365, "height": 900})
        _watch(page, failures)
        page.goto(f"{live_server.url}/", wait_until="load")
        _ready(page)

        search = page.locator("#home-search")
        search.click()
        search.press_sequentially("Zephyrix", delay=30)
        options = page.locator("#home-search-results [role='option']")
        expect(options.first).to_be_visible(timeout=5_000)
        assert search.get_attribute("aria-expanded") == "true"
        assert page.locator("#home-search-results").get_attribute("role") == "listbox"
        assert options.count() >= 2
        assert not page.locator(".site-header [role='combobox']").count()

        page.keyboard.press("ArrowDown")
        active = search.get_attribute("aria-activedescendant")
        assert (
            active
            and page.locator(f"#{active}").get_attribute("aria-selected") == "true"
        )
        page.keyboard.press("Enter")
        page.wait_for_url(lambda url: "/firmwares/" in url)

        page.goto(f"{live_server.url}/", wait_until="load")
        _ready(page)
        page.locator("#home-search").press_sequentially("Zephyrix", delay=30)
        expect(
            page.locator("#home-search-results [role='option']").first
        ).to_be_visible()
        page.keyboard.press("Escape")
        assert page.locator("#home-search").get_attribute("aria-expanded") == "false"
        assert not page.locator("#home-search-results").is_visible()
    assert not failures, failures


@pytest.mark.django_db(transaction=True)
def test_htmx_failures_are_visible_to_sighted_users(live_server):
    with chromium() as browser:
        page = browser.new_page(viewport={"width": 1365, "height": 900})
        page.route(
            "**/search/suggest/**",
            lambda route: route.fulfill(status=500, body="boom"),
        )
        page.goto(f"{live_server.url}/", wait_until="load")
        _ready(page)

        page.locator("#home-search").press_sequentially("camera", delay=30)
        alert = page.locator("#toast-region .toast-ui--danger")
        expect(alert).to_be_visible(timeout=5_000)
        assert "server hit a problem" in alert.inner_text()
        assert alert.get_attribute("role") == "alert"
        alert.get_by_role("button", name="Dismiss notification").click()
        expect(alert).to_have_count(0)
