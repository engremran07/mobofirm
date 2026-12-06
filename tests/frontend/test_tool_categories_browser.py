"""Browser checks of the public tool and guide categories.

Only categories with an active tool or a published guide are listed; an empty
category is a 404 and never appears in the navigation. Pages must not overflow at
360 and 1280 px and must log no console errors or warnings.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect, sync_playwright

from apps.blog.models import Post, PostStatus
from apps.firmwares.chipsets import create_chipset_record
from apps.firmwares.models import (
    Brand,
    DeviceDriver,
    FlashingGuideTemplate,
    FlashingTool,
    FlashingToolCategory,
    GeneratedFlashingGuide,
    Model,
)
from apps.firmwares.tool_categories import sync_reference_categories
from apps.users.models import CustomUser

WIDTHS = (360, 1280)


def _seed():
    sync_reference_categories()
    acme = Brand.objects.create(name="Acme", slug="acme")
    Brand.objects.create(name="Lonely", slug="lonely")
    legacy = FlashingToolCategory.objects.create(name="Legacy", slug="legacy")
    driver_category = FlashingToolCategory.objects.create(
        name="OEM USB driver sources", slug="oem-usb-drivers"
    )
    chipset = create_chipset_record(
        vendor="MediaTek", family="Helio", name="Helio G99", slug="mediatek-helio-g99"
    )
    Model.objects.create(brand=acme, name="Phone", slug="phone", chipset_ref=chipset)
    tool = FlashingTool.objects.create(
        category=legacy, name="Acme Flasher", slug="acme-flasher"
    )
    tool.chipsets.add(chipset)
    tool.supported_brands.add(acme)
    generic_tool = FlashingTool.objects.create(
        category=legacy, name="Generic MTK Flasher", slug="generic-mtk-flasher"
    )
    generic_tool.chipsets.add(chipset)
    driver = FlashingTool.objects.create(
        category=driver_category,
        name="Acme USB Driver Source",
        slug="acme-usb-driver-source",
        tool_type=FlashingTool.ToolType.OEM,
    )
    driver.supported_brands.add(acme)
    DeviceDriver.objects.create(
        name="Acme USB Driver Source",
        slug="acme-usb-driver-source",
        provider_name="Acme",
        brand=acme,
        source_url="https://support.example.test/acme/drivers",
        is_active=True,
    )
    DeviceDriver.objects.create(
        name="UMT chipset driver source",
        slug="umt-chipset-driver-source",
        provider_name="UMT",
        source_type=DeviceDriver.SourceType.SERVICE_TOOL,
        chipset=chipset,
        source_url="https://support.example.test/umt/drivers",
        is_active=True,
    )
    author = CustomUser.objects.create_user(
        username="cat-author", email="cat-author@example.test"
    )
    post = Post.objects.create(
        title="Flash an Acme", body="<p>Steps</p>", author=author
    )
    Post.objects.filter(pk=post.pk).update(
        status=PostStatus.PUBLISHED,
        is_published=True,
        publish_at=timezone.now() - timedelta(minutes=1),
        published_at=timezone.now() - timedelta(minutes=1),
    )
    template = FlashingGuideTemplate.objects.create(
        title_template="Flash an Acme",
        body_template="{steps}",
        guide_type=FlashingGuideTemplate.GuideType.STOCK_FLASH,
        brand=acme,
    )
    GeneratedFlashingGuide.objects.create(template=template, post=post, brand=acme)


@pytest.mark.django_db(transaction=True)
def test_only_non_empty_categories_are_public_and_pages_render_cleanly(live_server):
    _seed()
    console_messages: list[tuple[str, str]] = []
    page_errors: list[str] = []

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except PlaywrightError as error:
            pytest.fail(
                "Chromium is required for category browser checks. Install it with "
                "`.venv\\Scripts\\python.exe -m playwright install chromium`.\n"
                f"{error}"
            )
        page = browser.new_page(viewport={"width": 360, "height": 800})
        page.on(
            "console",
            lambda message: console_messages.append((message.type, message.text)),
        )
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        base = live_server.url

        def check_layout() -> None:
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 900})
                dims = page.evaluate(
                    "() => ({v: document.documentElement.clientWidth, d: document.documentElement.scrollWidth})"
                )
                assert dims["d"] <= dims["v"] + 1, (page.url, width)

        for width in WIDTHS:
            page.set_viewport_size({"width": width, "height": 900})
            page.goto(
                f"{base}{reverse('firmwares:flashing_tools')}", wait_until="networkidle"
            )
            browse = page.locator("[data-browse-categories]")
            expect(browse).to_be_visible()
            expect(browse.locator('[data-browse-group="chipset"]')).to_be_visible()
            expect(
                browse.locator('[data-browse-group="operating-system"]')
            ).to_be_visible()
            expect(browse.locator('[data-browse-group="brand"]')).to_have_count(0)
            for slug in (
                "chipsets-mediatek",
                "chipsets-mediatek-helio",
                "os-android",
            ):
                expect(browse.locator(f'a[href$="/category/{slug}/"]')).to_have_count(1)
            for slug in (
                "chipsets-qualcomm",
                "brand-lonely",
                "os-ios",
                "chipsets-mediatek-dimensity",
                "brand-acme",
            ):
                expect(browse.locator(f'a[href*="{slug}"]')).to_have_count(0)
        check_layout()

        desktop_tools = page.locator("#primary-navigation [data-nav-item]").filter(
            has_text="Tools & Guides"
        )
        desktop_tools.hover()
        expect(desktop_tools.get_by_role("link", name="Driver sources")).to_be_visible()

        page.set_viewport_size({"width": 360, "height": 800})
        page.get_by_role("button", name="Toggle navigation").click()
        mobile_navigation = page.locator("#mobile-navigation")
        expect(mobile_navigation).to_be_visible()
        mobile_tools = mobile_navigation.locator("[data-mobile-nav-group]").filter(
            has_text="Tools & Guides"
        )
        mobile_tools.locator("summary").click()
        expect(mobile_tools.get_by_role("link", name="Driver sources")).to_be_visible()
        page.get_by_role("button", name="Toggle navigation").click()

        page.locator("#tool-brand").fill("Acme")
        option = page.locator('#tool-brand-results [role="option"][data-value]')
        expect(option).to_have_count(1)
        option.click()
        brand_value = page.locator("#tool-brand-value").input_value()
        page.wait_for_function(
            "(value) => new URL(window.location.href).searchParams.get('brand') === value",
            arg=brand_value,
        )
        generic_tool_link = page.get_by_role("link", name="Generic MTK Flasher")
        assert generic_tool_link.count() == 1, (
            f"Brand filter did not render the chipset-linked tool: url={page.url!r}, "
            f"brand={brand_value!r}, query={page.locator('#tool-query').input_value()!r}"
        )
        expect(generic_tool_link).to_be_visible()
        expect(page.get_by_role("link", name="Acme Flasher")).to_be_visible()
        generic_tool_card = page.locator("article").filter(
            has=page.get_by_role("link", name="Generic MTK Flasher")
        )
        expect(generic_tool_card.locator(".tool-card__relations")).to_contain_text(
            "Chipset-linked"
        )
        check_layout()

        page.goto(
            f"{base}{reverse('firmwares:flashing_tools')}?category=oem-usb-drivers",
            wait_until="networkidle",
        )
        expect(
            page.get_by_role("heading", name="Flashing tools and guides")
        ).to_be_visible()
        expect(page.get_by_role("link", name="Acme USB Driver Source")).to_have_count(0)
        expect(
            page.locator("#tool-category option[value='oem-usb-drivers']")
        ).to_have_count(0)
        check_layout()

        page.goto(
            f"{base}{reverse('firmwares:driver_directory')}",
            wait_until="networkidle",
        )
        expect(page.get_by_role("heading", name="Driver sources")).to_be_visible()
        expect(page.get_by_role("link", name="Acme USB Driver Source")).to_be_visible()
        expect(
            page.get_by_role("link", name="UMT chipset driver source")
        ).to_be_visible()
        check_layout()

        page.goto(
            f"{base}{reverse('firmwares:driver_directory')}?brand=acme",
            wait_until="networkidle",
        )
        expect(page.get_by_role("link", name="Acme USB Driver Source")).to_be_visible()
        expect(
            page.get_by_role("link", name="UMT chipset driver source")
        ).to_be_visible()
        check_layout()

        page.goto(
            f"{base}{reverse('firmwares:driver_detail', kwargs={'slug': 'umt-chipset-driver-source'})}",
            wait_until="networkidle",
        )
        expect(
            page.get_by_role("heading", name="UMT chipset driver source")
        ).to_be_visible()
        expect(page.get_by_role("link", name="Acme Phone")).to_be_visible()
        expect(page.get_by_role("link", name="Flash an Acme")).to_be_visible()
        check_layout()

        page.goto(
            f"{base}{reverse('firmwares:flashing_guides')}",
            wait_until="networkidle",
        )
        expect(
            page.get_by_role("link", name="UMT chipset driver source")
        ).to_be_visible()
        check_layout()

        page.goto(
            f"{base}/firmwares/tools/category/oem-usb-drivers/",
            wait_until="networkidle",
        )
        assert page.url.endswith(reverse("firmwares:driver_directory"))
        check_layout()

        page.goto(
            f"{base}{reverse('firmwares:brand_detail', kwargs={'slug': 'acme'})}",
            wait_until="networkidle",
        )
        expect(
            page.get_by_role("heading", name="Driver sources for Acme")
        ).to_be_visible()
        expect(
            page.locator("#driver-sources").get_by_role(
                "link", name="Acme USB Driver Source"
            )
        ).to_be_visible()
        check_layout()

        page.goto(
            f"{base}{reverse('firmwares:model_detail', kwargs={'brand_slug': 'acme', 'model_slug': 'phone'})}",
            wait_until="networkidle",
        )
        expect(page.get_by_role("heading", name="Driver sources")).to_be_visible()
        expect(
            page.get_by_role("link", name="UMT chipset driver source")
        ).to_be_visible()
        check_layout()

        page.goto(
            f"{base}{reverse('firmwares:chipset_detail', kwargs={'slug': 'mediatek-helio-g99'})}",
            wait_until="networkidle",
        )
        expect(
            page.get_by_role("heading", name="Driver sources for MediaTek Helio G99")
        ).to_be_visible()
        expect(
            page.get_by_role("link", name="UMT chipset driver source")
        ).to_be_visible()
        check_layout()

        page.goto(
            f"{base}/firmwares/tools/category/chipsets-mediatek/",
            wait_until="networkidle",
        )
        expect(
            page.locator('a[href="/firmwares/tools/category/chipsets-mediatek-helio/"]')
        ).to_be_visible()
        assert not page.locator('a[href*="dimensity"]').count()
        check_layout()

        for slug in ("chipsets-qualcomm", "brand-lonely", "os-ios"):
            assert (
                page.request.get(f"{base}/firmwares/tools/category/{slug}/").status
                == 404
            )
        redirect = page.request.get(
            f"{base}/firmwares/tools/category/chipsets-mediatek-dimensity/",
            max_redirects=0,
        )
        assert redirect.status == 302
        assert redirect.headers["location"].endswith("/chipsets-mediatek/")

        page.goto(
            f"{base}{reverse('firmwares:flashing_guides')}", wait_until="networkidle"
        )
        select = page.locator("#guide-category")
        expect(select).to_be_visible()
        options = select.locator("option").all_text_contents()
        assert (
            "Acme" in options
            and "Lonely" not in options
            and "Qualcomm chipsets" not in options
        )
        select.select_option("brand-acme")
        expect(page.get_by_role("link", name="Flash an Acme")).to_be_visible()
        check_layout()

        assert not page_errors
        assert not [
            item for item in console_messages if item[0] in {"error", "warning"}
        ]
        browser.close()
