"""Central search in the browser: homepage suggestions, scopes, and results."""

from __future__ import annotations

import pytest
from django.urls import reverse
from playwright.sync_api import Page

from apps.firmwares.models import Brand, DeviceDriver, Model
from apps.pages.models import Page as ContentPage
from tests.frontend.browser_support import (
    WIDTHS,
    box_of,
    chromium,
    dismiss_dialogs,
    overflow,
    ready,
    watch,
)

SEARCH = "#home-search"
HOSTILE = '"><img src=x onerror=alert(1)>'


def _catalog() -> None:
    zephyrix = Brand.objects.create(name="Zephyrix", slug="zephyrix")
    Brand.objects.create(name="Zebra Mobile", slug="zebra-mobile")
    Model.objects.create(brand=zephyrix, name="Zephyr One", slug="zephyr-one")


def _wait_options(page: Page) -> None:
    page.wait_for_function(
        "() => document.querySelectorAll('#home-search-results [role=option]').length > 0"
    )


@pytest.mark.django_db(transaction=True)
def test_catalog_search_triggers_on_the_scoped_input(live_server):
    _catalog()
    failures: list[str] = []
    with chromium() as browser:
        page = browser.new_page(viewport={"width": 1365, "height": 900})
        watch(page, failures)
        page.goto(f"{live_server.url}/")
        ready(page)

        page.locator(SEARCH).click()
        page.keyboard.type("Zephyr")
        page.locator("#home-search-results [data-kind='model']").wait_for(
            state="visible"
        )
        assert page.url.endswith("/")
        assert not page.locator(".site-header [role='combobox']").count()

        page.goto(f"{live_server.url}{reverse('firmwares:universal_search')}")
        ready(page)
        page.locator("#search-query").fill("Zephyr")
        page.locator("#search-results").get_by_role("link", name="Zephyr One").wait_for(
            state="visible"
        )
        page.wait_for_url("**?q=Zephyr")

    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_home_search_suggests_per_keystroke_and_navigates_by_keyboard(live_server):
    _catalog()
    for index in range(5):
        Brand.objects.create(
            name=f"Zephyr Devices {index}",
            slug=f"zephyr-devices-{index}",
        )
    failures: list[str] = []
    dialogs: list[str] = []
    requests: list[str] = []

    with chromium() as browser:
        page = browser.new_page(viewport={"width": 704, "height": 900})
        watch(page, failures)
        dismiss_dialogs(page, dialogs)
        page.on(
            "request",
            lambda request: (
                requests.append(request.url)
                if "/search/suggest/" in request.url
                else None
            ),
        )
        page.goto(f"{live_server.url}/")
        ready(page)

        search = page.locator(SEARCH)
        search.click()
        page.keyboard.type("zep")
        _wait_options(page)
        page.wait_for_function(
            "() => [...document.querySelectorAll('#home-search-results .combobox-title')]"
            ".some(node => node.textContent.includes('Zephyrix'))"
        )
        titles = page.locator("#home-search-results .combobox-title").all_inner_texts()
        assert "Zephyrix" in titles
        assert "Zephyr One" in titles
        assert "Zebra Mobile" not in titles
        assert search.get_attribute("aria-expanded") == "true"
        assert any("q=zep" in url for url in requests)

        popup = box_of(page.locator("#home-search-results"))
        hero = box_of(page.locator(".home-hero"))
        hero_bottom = hero["y"] + hero["height"]
        assert popup["y"] + popup["height"] > hero_bottom
        visible_beyond_hero = page.evaluate(
            """({x, y}) =>
              document.elementFromPoint(x, y)?.closest("#home-search-results") !== null""",
            {"x": popup["x"] + popup["width"] / 2, "y": hero_bottom + 2},
        )
        assert visible_beyond_hero

        page.keyboard.press("ArrowDown")
        active = search.get_attribute("aria-activedescendant")
        assert active
        assert page.locator(f"#{active}").get_attribute("aria-selected") == "true"
        page.keyboard.press("Enter")
        page.wait_for_url("**/firmwares/**")
        assert page.url.startswith(f"{live_server.url}/firmwares/")

    assert not dialogs
    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_home_search_scopes_suggestions_and_full_results(live_server):
    _catalog()
    ContentPage.objects.create(
        slug="zephyr-reference",
        title="Zephyrix reference",
        content="A public reference page for Zephyrix.",
        status=ContentPage.Status.PUBLISHED,
    )
    failures: list[str] = []

    with chromium() as browser:
        page = browser.new_page(viewport={"width": 1365, "height": 900})
        watch(page, failures)
        page.goto(f"{live_server.url}/")
        ready(page)

        search = page.locator(SEARCH)
        scope = page.locator("#home-search-scope")
        assert not scope.input_value()
        assert scope.locator("option").evaluate_all(
            "options => options.map(option => [option.textContent.trim(), option.value])"
        ) == [
            ["Entire site", ""],
            ["Brands", "brand"],
            ["Devices", "model,variant"],
            ["Chipsets", "chipset"],
            ["Tools", "tool"],
            ["Drivers", "driver"],
            ["Firmware", "firmware_type,firmware"],
            ["Articles & topics", "blog,blog_category,tag,page"],
            ["Marketplace", "listing"],
            ["Offers", "offer"],
        ]

        search.fill("Zephyrix")
        page.locator("#home-search-results").get_by_text(
            "Zephyrix reference", exact=True
        ).wait_for(state="visible")

        scope.select_option(label="Brands")
        page.wait_for_function(
            "() => [...document.querySelectorAll('#home-search-results .combobox-title')]"
            ".some(node => node.textContent.includes('Zephyrix'))"
            " && ![...document.querySelectorAll('#home-search-results .combobox-title')]"
            ".some(node => node.textContent.includes('Zephyr One'))"
            " && ![...document.querySelectorAll('#home-search-results .combobox-title')]"
            ".some(node => node.textContent.includes('Zephyrix reference'))"
        )
        page.locator("#home-search-results .combobox-all").click()
        page.wait_for_url("**/search/?q=Zephyrix*")

        assert "kinds=brand" in page.url
        assert not page.locator("#search-group-page").count()
        assert not page.locator("#search-group-model").count()
        assert page.locator("#search-group-brand").count() == 1

    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_driver_scope_searches_reviewed_driver_sources(live_server):
    brand = Brand.objects.create(name="Zephyrix", slug="zephyrix")
    DeviceDriver.objects.create(
        name="Zephyrix USB Driver",
        slug="zephyrix-usb-driver",
        provider_name="Zephyrix",
        brand=brand,
        is_active=True,
    )
    failures: list[str] = []

    with chromium() as browser:
        page = browser.new_page(viewport={"width": 1365, "height": 900})
        watch(page, failures)
        page.goto(f"{live_server.url}/")
        ready(page)

        page.locator("#home-search-scope").select_option(label="Drivers")
        page.locator(SEARCH).fill("Zephyrix")
        page.locator("#home-search-results").get_by_role(
            "option", name="Zephyrix USB Driver"
        ).wait_for(state="visible")

    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_home_search_keeps_a_plain_scoped_get_form(live_server):
    _catalog()
    with chromium() as browser:
        context = browser.new_context(java_script_enabled=False)
        page = context.new_page()
        page.goto(f"{live_server.url}/")
        page.locator("#home-search-scope").select_option(label="Brands")
        page.locator(SEARCH).fill("Zephyrix")
        page.keyboard.press("Enter")
        page.wait_for_url("**/search/**")
        query = page.evaluate(
            "() => Object.fromEntries(new URLSearchParams(location.search))"
        )
        assert query.get("q") == "Zephyrix"
        assert query.get("kinds") == "brand"
        assert page.locator("#search-group-brand").count() == 1
        assert not page.locator("#search-group-model").count()
        context.close()


@pytest.mark.django_db(transaction=True)
def test_no_match_offers_request_links_and_results_page_matches(live_server):
    _catalog()
    failures: list[str] = []

    with chromium() as browser:
        page = browser.new_page(viewport={"width": 1365, "height": 900})
        watch(page, failures)
        page.goto(f"{live_server.url}/")
        ready(page)

        page.locator(SEARCH).click()
        page.keyboard.type("qqzzvv")
        page.wait_for_function(
            "() => document.querySelector('#home-search-results [data-request-cta]')"
        )
        ctas = page.locator("#home-search-results [data-request-cta]")
        assert ctas.count() == 5
        assert "qqzzvv" in (ctas.first.get_attribute("href") or "")

        page.goto(f"{live_server.url}{reverse('search:results')}?q=qqzzvv")
        ready(page)
        assert page.get_by_text("No results").count() == 1
        assert page.locator("#request-missing a").count() >= 5

        page.goto(f"{live_server.url}{reverse('search:results')}?q=zephyr")
        ready(page)
        assert page.get_by_role("heading", name="Brands").count() == 1
        assert (
            page.locator("section[aria-labelledby='search-group-brand']")
            .get_by_role("link", name="Zephyrix")
            .count()
            == 1
        )

    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_hostile_queries_are_rendered_inert(live_server):
    _catalog()
    failures: list[str] = []
    dialogs: list[str] = []

    with chromium() as browser:
        page = browser.new_page(viewport={"width": 1365, "height": 900})
        watch(page, failures)
        dismiss_dialogs(page, dialogs)
        page.goto(f"{live_server.url}{reverse('search:results')}")
        ready(page)

        page.goto(f"{live_server.url}/")
        ready(page)
        page.locator(SEARCH).click()
        page.keyboard.type(HOSTILE)
        page.wait_for_function(
            "() => document.querySelector('#home-search-results .combobox-empty')"
        )
        assert not page.locator("#home-search-results img").count()

        page.goto(f"{live_server.url}{reverse('search:results')}", wait_until="load")
        page.goto(
            f"{live_server.url}/search/?q="
            + "%22%3E%3Cimg+src%3Dx+onerror%3Dalert(1)%3E"
        )
        ready(page)
        assert not page.locator("#search-results img").count()
        assert page.locator("#results-query").input_value() == HOSTILE

    assert not dialogs
    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_search_pages_have_no_overflow_or_console_problems(live_server):
    _catalog()
    failures: list[str] = []

    with chromium() as browser:
        page = browser.new_page()
        watch(page, failures)
        for width in WIDTHS:
            page.set_viewport_size({"width": width, "height": 900})
            for path in (
                "/",
                "/search/",
                "/search/?q=zephyr",
                "/search/?q=qqzzvv",
            ):
                page.goto(f"{live_server.url}{path}")
                ready(page)
                dimensions = overflow(page)
                if dimensions["document"] > dimensions["viewport"] + 1:
                    offenders = page.evaluate(
                        """() => [...document.querySelectorAll("body *")]
                          .map((element) => {
                            const bounds = element.getBoundingClientRect();
                            return {
                              tag: element.tagName,
                              className: element.className,
                              right: Math.round(bounds.right),
                              width: Math.round(bounds.width),
                            };
                          })
                          .filter((element) => element.width > 0 && element.right > innerWidth + 1)
                          .slice(0, 10)"""
                    )
                    failures.append(
                        f"{path} at {width}px overflows: {dimensions}; elements={offenders}"
                    )
                assert page.locator("h1").count() >= 1

    assert not failures, "\n".join(failures)
