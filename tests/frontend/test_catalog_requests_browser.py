"""End-user catalogue requests in the browser: cascade, dedupe hints, CTAs, layout."""

from __future__ import annotations

import pytest

from apps.firmwares.models import (
    BrandCreationRequest,
    ModelCreationRequest,
    VariantCreationRequest,
)
from tests.frontend.browser_support import (
    WIDTHS,
    dismiss_dialogs,
    login_cookie,
    make_user,
    overflow,
    ready,
    session_context,
    visit_all,
    watch,
)
from tests.frontend.catalog_browser_support import (
    locked_chromium,
    open_page,
    option_titles,
    pick,
    seed_catalog,
)

REQUEST_PATHS = [
    "/firmwares/requests/",
    "/firmwares/requests/brand/",
    "/firmwares/requests/model/",
    "/firmwares/requests/variant/",
    "/firmwares/requests/firmware/",
    "/firmwares/requests/chipset/",
    "/firmwares/requests/mine/",
]


@pytest.mark.django_db(transaction=True)
def test_signed_out_visitors_get_a_sign_in_then_request_prompt(live_server):
    """Direct anonymous visitors to sign in before requesting a missing brand."""
    seed_catalog()
    failures: list[str] = []

    with locked_chromium() as browser:
        page = browser.new_page(viewport={"width": 1365, "height": 900})
        watch(page, failures)
        open_page(page, live_server, "/firmwares/brands/")

        cta = page.locator("[data-request-cta='brand']").first
        assert cta.is_visible()
        href = cta.get_attribute("href") or ""
        assert "login" in href
        assert "next=" in href

    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_a_model_request_needs_the_brand_and_takes_an_optional_chipset(live_server):
    """Require a brand pick, then submit a model request with an optional chipset."""
    data = seed_catalog()
    user = make_user("model-requester")
    cookies = login_cookie(user)
    failures: list[str] = []
    dialogs: list[str] = []
    requests: list[tuple[str, str]] = []

    with locked_chromium() as browser:
        context = session_context(browser, live_server, cookies)
        page = context.new_page()
        watch(page, failures)
        dismiss_dialogs(page, dialogs)
        page.on(
            "request",
            lambda request: requests.append((request.method, request.url)),
        )
        open_page(page, live_server, "/firmwares/requests/model/")
        assert page.get_by_text("Firmware demand is included.").is_visible()

        page.fill("#id_name", "Acme Three")
        page.get_by_role("button", name="Send model request").click()
        assert not dialogs, f"Unexpected native dialog: {dialogs}"
        assert page.locator("#request-brand_errors").is_visible()
        assert (
            "Brand is required. Pick one from the list."
            in page.locator("#request-brand_errors").inner_text()
        )
        assert not any(
            method == "POST" and url.endswith("/firmwares/requests/model/")
            for method, url in requests
        ), f"Invalid model request reached the server; requests={requests}"

        pick(page, "request-brand", "acme", "Acme Mobile")
        pick(page, "request-chipset", "helio", "Helio G99")
        page.fill("#id_name", "Acme Three")
        page.wait_for_selector("#request-check >> text=No existing match")
        page.get_by_role("button", name="Send model request").click()
        page.wait_for_url("**/firmwares/requests/mine/")
        assert page.get_by_text("Acme Three").count() >= 1
        assert page.get_by_text("pending", exact=False).count() >= 1
        context.close()

    pending = ModelCreationRequest.objects.get()
    assert (pending.brand, pending.chipset, pending.requested_by) == (
        data["acme"],
        data["chipset"],
        user,
    )
    assert not dialogs
    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_homepage_request_actions_explain_model_firmware_and_fit_viewports(
    live_server,
):
    """Explain missing-catalogue actions and check homepage responsive behavior."""
    seed_catalog()
    failures: list[str] = []

    with locked_chromium() as browser:
        page = browser.new_page(viewport={"width": 1365, "height": 900})
        watch(page, failures)
        open_page(page, live_server, "/")

        bento = page.locator(".home-bento")
        request_link = bento.get_by_role(
            "link", name="Request a missing model or firmware"
        )
        assert request_link.count() == 1
        assert bento.locator(".home-bento__link").count() == 2
        assert not bento.get_by_role("link", name="Find flashing tools").count()

        request_link.click()
        page.wait_for_url("**/firmwares/requests/")
        assert page.get_by_text(
            "Approving a missing-model request also opens or joins an Official "
            "firmware request"
        ).is_visible()

        for width in WIDTHS:
            page.set_viewport_size({"width": width, "height": 900})
            open_page(page, live_server, "/")
            ready(page)
            dimensions = overflow(page)
            assert dimensions["document"] <= dimensions["viewport"] + 1

    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_existing_names_are_flagged_before_sending(live_server):
    """Block duplicate brand requests before they are persisted."""
    seed_catalog()
    cookies = login_cookie(make_user("dupe-requester"))
    failures: list[str] = []

    with locked_chromium() as browser:
        context = session_context(browser, live_server, cookies)
        page = context.new_page()
        watch(page, failures)
        open_page(page, live_server, "/firmwares/requests/brand/")

        page.fill("#id_name", "Acme Mobile")
        page.wait_for_selector("#request-check >> text=already exists")
        page.get_by_role("button", name="Send brand request").click()
        page.wait_for_load_state("load")
        assert page.get_by_text("already exists in the catalogue").count() >= 1
        context.close()

    assert not BrandCreationRequest.objects.exists()
    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_the_variant_form_cascades_brand_then_model(live_server):
    """Limit model choices by brand and submit a valid variant request."""
    data = seed_catalog()
    cookies = login_cookie(make_user("variant-requester"))
    failures: list[str] = []

    with locked_chromium() as browser:
        context = session_context(browser, live_server, cookies)
        page = context.new_page()
        watch(page, failures)
        open_page(page, live_server, "/firmwares/requests/variant/")

        assert page.locator("#request-model").is_disabled()
        pick(page, "request-brand", "acme", "Acme Mobile")
        assert page.locator("#request-model").is_enabled()

        page.locator("#request-model").click()
        page.keyboard.type("zenith")
        page.wait_for_timeout(600)
        assert not any(
            "Zenith" in title for title in option_titles(page, "request-model")
        )
        page.locator("#request-model").fill("")
        pick(page, "request-model", "acme", "Acme One")

        page.fill("#id_name", "India")
        page.fill("#id_region", "IN")
        page.get_by_role("button", name="Send variant request").click()
        page.wait_for_url("**/firmwares/requests/mine/")
        context.close()

    pending = VariantCreationRequest.objects.get()
    assert pending.model == data["model"]
    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_the_upload_variant_field_adapts_to_the_chosen_model(live_server):
    """Update variant choices when the selected upload model changes."""
    seed_catalog()
    cookies = login_cookie(make_user("variant-adapter"))
    failures: list[str] = []

    with locked_chromium() as browser:
        context = session_context(browser, live_server, cookies)
        page = context.new_page()
        watch(page, failures)
        open_page(page, live_server, "/firmwares/upload/")

        assert page.locator("#upload-variant").is_disabled()
        pick(page, "upload-brand", "acme", "Acme Mobile")
        pick(page, "upload-model", "acme one", "Acme One")
        page.wait_for_selector("#upload-variant[role=combobox]")
        assert page.locator("#upload-variant").get_attribute("placeholder") == (
            "e.g. AI2401_A"
        )
        pick(page, "upload-variant", "glob", "Global")
        assert page.locator("#upload-variant-value").input_value()
        assert page.locator("input[name=variant]").count() == 1

        pick(page, "upload-model", "acme two", "Acme Two")
        page.wait_for_selector("#upload-variant[readonly]")
        assert page.locator("#upload-variant").input_value() == "No specific variant"
        assert not page.locator("input[name=variant]").input_value()

        pick(page, "upload-model", "acme one", "Acme One")
        page.wait_for_selector("#upload-variant[role=combobox]")
        assert not page.locator("#upload-variant-value").input_value()
        context.close()

    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_a_variant_request_needs_an_identifying_field_and_shows_examples(live_server):
    """Require variant identity and accept valid identifying details."""
    data = seed_catalog()
    cookies = login_cookie(make_user("variant-examples"))
    failures: list[str] = []

    with locked_chromium() as browser:
        context = session_context(browser, live_server, cookies)
        page = context.new_page()
        watch(page, failures)
        open_page(page, live_server, "/firmwares/requests/variant/")

        assert page.locator("#id_model_code").get_attribute("placeholder") == "AI2401_A"
        assert page.locator("#id_region").get_attribute("placeholder") == "Global"
        assert page.locator("#id_memory").get_attribute("placeholder") == (
            "8 GB / 256 GB"
        )
        assert page.locator("#id_model_code_help").inner_text()

        pick(page, "request-brand", "acme", "Acme Mobile")
        pick(page, "request-model", "acme", "Acme One")
        page.wait_for_load_state("networkidle")
        page.fill("#id_name", "Only a name")
        page.wait_for_load_state("networkidle")
        page.get_by_role("button", name="Send variant request").click()
        page.wait_for_load_state("load")
        assert page.get_by_text("Give at least one of").count() >= 1

        page.fill("#id_model_code", "ai2401 d")
        page.wait_for_load_state("networkidle")
        page.get_by_role("button", name="Send variant request").click()
        page.wait_for_url("**/firmwares/requests/mine/")
        context.close()

    pending = VariantCreationRequest.objects.get()
    assert (pending.model, pending.model_code) == (data["model"], "AI2401_D")
    assert not failures, "\n".join(failures)


@pytest.mark.django_db(transaction=True)
def test_request_pages_fit_every_viewport_and_stay_quiet(live_server):
    """Verify all request pages load without browser errors or overflow."""
    seed_catalog()
    cookies = login_cookie(make_user("layout-user"))
    failures: list[str] = []

    with locked_chromium() as browser:
        context = session_context(browser, live_server, cookies)
        page = context.new_page()
        watch(page, failures)
        visit_all(page, live_server, REQUEST_PATHS, failures, widths=WIDTHS)

        for width in WIDTHS:
            page.set_viewport_size({"width": width, "height": 900})
            open_page(page, live_server, "/firmwares/requests/variant/")
            ready(page)
            dimensions = overflow(page)
            assert dimensions["document"] <= dimensions["viewport"] + 1
        context.close()

    assert not failures, "\n".join(failures)
