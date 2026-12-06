"""Verify catalog, firmware detail, and device-driver browser workflows."""

from __future__ import annotations

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import Page, expect

from apps.blog.models import Post, PostSource, PostStatus
from apps.firmwares.chipsets import create_chipset_record
from apps.firmwares.models import (
    Brand,
    DeviceDriver,
    EngineeringFirmware,
    FirmwarePackageFormat,
    FirmwareSourceType,
    FlashingGuideTemplate,
    FlashingTool,
    FlashingToolCategory,
    GeneratedFlashingGuide,
    Model,
    OfficialFirmware,
    UnclassifiedFirmware,
    Variant,
    VerificationReport,
)
from apps.firmwares.tracking_models import FirmwareLinkReport
from apps.users.models import CustomUser
from tests.frontend.browser_support import (
    chromium,
    collect_console,
    record_page_errors,
)


def _assert_catalog_fits_widths(page: Page) -> None:
    """Check that the current catalog state fits supported viewport widths."""
    for width in (390, 768, 1365):
        page.set_viewport_size({"width": width, "height": 900})
        dimensions = page.evaluate(
            "() => ({viewport: document.documentElement.clientWidth, "
            "document: document.documentElement.scrollWidth})"
        )
        assert dimensions["document"] <= dimensions["viewport"] + 1, (
            f"Horizontal overflow at {width}px: {dimensions}"
        )


def _create_catalog_graph_routes() -> tuple[tuple[str, ...], tuple[str, ...], str]:
    """Create connected catalog records and return the public routes to verify."""
    brand = Brand.objects.create(name="Northstar", slug="northstar")
    chipset = create_chipset_record(
        vendor="MediaTek",
        name="Helio G99",
        slug="mediatek-helio-g99",
    )
    model = Model.objects.create(
        brand=brand,
        name="Atlas One",
        slug="atlas-one",
        chipset_ref=chipset,
    )
    variant = Variant.objects.create(
        model=model,
        name="Global",
        slug="global",
        chipset_ref=chipset,
    )
    driver = DeviceDriver.objects.create(
        name="Northstar USB driver",
        slug="northstar-usb-driver",
        provider_name="Northstar",
        chipset=chipset,
        source_url="https://support.example.test/driver",
        is_active=True,
    )
    tool = FlashingTool.objects.create(
        category=FlashingToolCategory.objects.create(
            name="Service tools",
            slug="service-tools",
        ),
        name="Atlas Service Utility",
        slug="atlas-service-utility",
        is_active=True,
    )
    tool.supported_brands.add(brand)
    tool.chipsets.add(chipset)
    firmware = OfficialFirmware.objects.create(
        original_file_name="atlas-one.zip",
        stored_file_path="/firmware/atlas-one.zip",
        brand=brand,
        model=model,
        variant=variant,
        is_verified=True,
    )
    author = CustomUser.objects.create_user(
        username="browser-catalog-graph-author",
        email="browser-catalog-graph-author@example.test",
    )
    model_post = Post.objects.create(
        title="Atlas One firmware catalog",
        slug="atlas-one-firmware-catalog",
        body="<p>Catalog details.</p>",
        author=author,
        firmware_brand=brand,
        firmware_model=model,
    )
    published_at = timezone.now()
    Post.objects.filter(pk=model_post.pk).update(
        status=PostStatus.PUBLISHED,
        is_published=True,
        publish_at=published_at,
        published_at=published_at,
    )
    guide_post = Post.objects.create(
        title="Atlas One flashing guide",
        slug="atlas-one-flashing-guide",
        body="<p>Guide details.</p>",
        author=author,
        content_source=PostSource.AUTOMATED,
    )
    Post.objects.filter(pk=guide_post.pk).update(
        status=PostStatus.PUBLISHED,
        is_published=True,
        publish_at=published_at,
        published_at=published_at,
    )
    GeneratedFlashingGuide.objects.create(
        template=FlashingGuideTemplate.objects.create(
            title_template=guide_post.title,
            body_template="{steps}",
            guide_type=FlashingGuideTemplate.GuideType.STOCK_FLASH,
            brand=brand,
        ),
        post=guide_post,
        brand=brand,
        model=model,
    )
    guide_url = guide_post.get_absolute_url()
    related_links = (
        chipset.vendor.get_absolute_url(),
        driver.get_absolute_url(),
        reverse("firmwares:flashing_tool_detail", kwargs={"slug": tool.slug}),
    )
    page_urls = (
        chipset.vendor.get_absolute_url(),
        reverse(
            "firmwares:model_detail",
            kwargs={"brand_slug": brand.slug, "model_slug": model.slug},
        ),
        reverse(
            "firmwares:firmware_detail",
            kwargs={"firmware_type": "official", "firmware_id": firmware.pk},
        ),
        model_post.get_absolute_url(),
        guide_url,
    )
    return page_urls, related_links, guide_url


@pytest.mark.django_db(transaction=True)
def test_firmware_formats_unclassified_records_and_tools_render_responsively(
    live_server,
):
    """Filter firmware by package type and inspect related tool sources."""
    samsung = Brand.objects.create(name="Samsung", slug="samsung")
    model = Model.objects.create(
        brand=samsung,
        name="Galaxy S24 Ultra",
        slug="galaxy-s24-ultra",
        model_code="SM-S928B",
    )
    OfficialFirmware.objects.create(
        original_file_name="fastboot-sample.tgz",
        stored_file_path="/firmware/fastboot-sample.tgz",
        file_size=len(b"fastboot-test-bytes"),
        brand=samsung,
        model=model,
        package_format=FirmwarePackageFormat.FASTBOOT_ROM,
        is_verified=True,
    )
    UnclassifiedFirmware.objects.create(
        original_file_name="unclassified-reviewed.zip",
        stored_file_path="/firmware/unclassified-reviewed.zip",
        file_size=len(b"unclassified-test-bytes"),
        brand=samsung,
        model=model,
        is_verified=True,
    )
    category = FlashingToolCategory.objects.create(
        name="Official utilities",
        slug="official-utilities",
    )
    tool = FlashingTool.objects.create(
        category=category,
        name="Vendor Utility",
        slug="vendor-utility",
        official_url="https://tools.example.test/vendor",
        is_active=True,
    )
    tool.supported_brands.add(samsung)
    driver = DeviceDriver.objects.create(
        name="Samsung USB driver",
        slug="samsung-usb-driver",
        provider_name="Samsung",
        brand=samsung,
        source_url="https://developer.samsung.com/android-usb-driver",
        is_active=True,
    )

    console_errors: list[str] = []
    console_warnings: list[str] = []
    page_errors: list[str] = []
    with chromium() as browser:
        page = browser.new_page(viewport={"width": 390, "height": 844})
        collect_console(page, console_errors, console_warnings)
        record_page_errors(page, page_errors)

        page.goto(
            f"{live_server.url}{reverse('firmwares:browse')}",
            wait_until="networkidle",
            timeout=15_000,
        )
        page.locator("#firmware-package-format").select_option("fastboot_rom")
        fastboot_row = page.locator("article").filter(has_text="fastboot-sample.tgz")
        expect(fastboot_row).to_be_visible()
        expect(fastboot_row).to_contain_text("Fastboot ROM")
        page.locator("#firmware-package-format").select_option("")
        page.locator("#firmware-type").select_option("unclassified")
        unclassified_row = page.locator("article").filter(
            has_text="unclassified-reviewed.zip"
        )
        expect(unclassified_row).to_be_visible()

        tool_path = reverse(
            "firmwares:flashing_tool_detail",
            kwargs={"slug": tool.slug},
        )
        page.goto(
            f"{live_server.url}{tool_path}",
            wait_until="networkidle",
            timeout=15_000,
        )
        expect(
            page.get_by_role("link", name="Visit official tool source")
        ).to_have_attribute("href", tool.official_url)
        expect(
            page.get_by_role("heading", name="Related driver sources")
        ).to_be_visible()
        expect(page.get_by_role("link", name=driver.name)).to_have_attribute(
            "href", driver.get_absolute_url()
        )

        _assert_catalog_fits_widths(page)

        assert not page_errors
        assert not console_errors
        assert not console_warnings


@pytest.mark.django_db(transaction=True)
def test_unisoc_chipset_alias_notice_is_visible_without_layout_overflow(live_server):
    """Show chipset aliases and avoid horizontal overflow on the detail page."""
    chipset = create_chipset_record(
        vendor="Unisoc",
        name="SC9863A",
        slug="unisoc-sc9863a",
        aliases=["Spreadtrum SC9863A", "RDA Microelectronics SC9863A"],
    )
    errors: list[str] = []
    with chromium() as browser:
        page = browser.new_page(viewport={"width": 390, "height": 844})
        record_page_errors(page, errors)
        page.goto(
            f"{live_server.url}"
            f"{reverse('firmwares:chipset_detail', kwargs={'slug': chipset.slug})}",
            wait_until="load",
        )
        expect(page.get_by_role("heading", name="About UNISOC naming")).to_be_visible()
        expect(page.get_by_text("Spreadtrum SC9863A")).to_be_visible()
        expect(page.get_by_text("RDA Microelectronics SC9863A")).to_be_visible()
        _assert_catalog_fits_widths(page)
        assert not errors


@pytest.mark.django_db(transaction=True)
def test_external_firmware_link_report_submits_from_the_public_detail_page(live_server):
    """Submit an external-link report and verify its persisted review state."""
    brand = Brand.objects.create(name="Northstar", slug="northstar")
    model = Model.objects.create(
        brand=brand,
        name="Atlas One",
        slug="atlas-one",
    )
    firmware = OfficialFirmware.objects.create(
        original_file_name="external-atlas.zip",
        source_type=FirmwareSourceType.EXTERNAL,
        external_url="https://downloads.example.invalid/atlas.zip",
        brand=brand,
        model=model,
        is_verified=True,
    )
    browser_errors: list[str] = []
    console_errors: list[str] = []
    console_warnings: list[str] = []
    with chromium() as browser:
        page = browser.new_page(viewport={"width": 390, "height": 844})
        record_page_errors(page, browser_errors)
        collect_console(page, console_errors, console_warnings)
        firmware_path = reverse(
            "firmwares:firmware_detail",
            kwargs={"firmware_type": "official", "firmware_id": firmware.pk},
        )
        page.goto(
            f"{live_server.url}{firmware_path}",
            wait_until="networkidle",
            timeout=15_000,
        )

        report = page.locator("details").filter(
            has=page.get_by_text("Report a broken download link")
        )
        expect(report).to_be_visible()
        report.locator("summary").click()
        report.locator("select[name='reason']").select_option("broken")
        report.locator("textarea[name='details']").fill(
            "The host says this file is unavailable."
        )
        report.get_by_role("button", name="Send report").click()

        expect(
            page.get_by_text("The external download report was sent for review.")
        ).to_be_visible()
        assert not browser_errors
        assert not console_errors
        assert not console_warnings
        _assert_catalog_fits_widths(page)
    assert FirmwareLinkReport.objects.filter(
        object_id=firmware.pk,
        reason=FirmwareLinkReport.Reason.BROKEN,
        details="The host says this file is unavailable.",
        status=FirmwareLinkReport.Status.OPEN,
    ).exists()


@pytest.mark.django_db(transaction=True)
def test_member_can_submit_firmware_feedback_and_see_related_drivers(live_server):
    """Submit member firmware feedback and verify the review record."""
    brand = Brand.objects.create(name="Northstar", slug="northstar")
    model = Model.objects.create(
        brand=brand,
        name="Atlas One",
        slug="atlas-one",
    )
    firmware = EngineeringFirmware.objects.create(
        original_file_name="atlas-readback.zip",
        stored_file_path="firmwares/atlas-readback.zip",
        brand=brand,
        model=model,
        is_verified=True,
    )
    DeviceDriver.objects.create(
        name="Northstar USB driver",
        slug="northstar-usb-driver",
        provider_name="Northstar",
        brand=brand,
        source_url="https://support.example.test/driver",
        is_active=True,
    )
    user = CustomUser.objects.create_user(
        username="browser-feedback-member",
        email="browser-feedback-member@example.test",
        email_verified_at=timezone.now(),
    )
    test_client = Client()
    test_client.force_login(user)
    session_cookie = test_client.cookies[settings.SESSION_COOKIE_NAME].value
    browser_errors: list[str] = []
    console_messages: list[tuple[str, str]] = []
    with chromium() as browser:
        context = browser.new_context(viewport={"width": 390, "height": 844})
        context.add_cookies(
            [
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": session_cookie,
                    "url": live_server.url,
                }
            ]
        )
        page = context.new_page()
        record_page_errors(page, browser_errors)
        page.on(
            "console",
            lambda message: console_messages.append((message.type, message.text)),
        )
        detail_url = reverse(
            "firmwares:firmware_detail",
            kwargs={"firmware_type": "engineering", "firmware_id": firmware.pk},
        )
        page.goto(
            f"{live_server.url}{detail_url}",
            wait_until="networkidle",
            timeout=15_000,
        )
        expect(page.get_by_text("Northstar USB driver")).to_be_visible()
        if page.locator("[data-device-registration-dialog]").is_visible():
            page.get_by_role("button", name="Not now").click()
        page.get_by_role("link", name="Test this firmware").click()
        expect(
            page.get_by_role("heading", name="Test atlas-readback.zip")
        ).to_be_visible()
        page.get_by_label("Test outcome").select_option("pass")
        page.get_by_label("What did you test?").select_option("readback")
        page.get_by_label("What happened?").fill(
            "Read-back booted and reached the home screen."
        )
        page.get_by_role("button", name="Send for staff review").click()
        expect(
            page.get_by_text(
                "Your test feedback was sent to staff for review. "
                "Rewards are issued only after approval."
            )
        ).to_be_visible()
        _assert_catalog_fits_widths(page)
        assert not browser_errors
        assert not [
            item for item in console_messages if item[0] in {"error", "warning"}
        ]

    report = VerificationReport.objects.get(contributor=user)
    assert report.firmware_target == firmware
    assert report.status == VerificationReport.Status.SUBMITTED


@pytest.mark.django_db(transaction=True)
def test_chipset_vendor_graph_is_visible_across_public_catalog_pages(live_server):
    """Expose chipset, driver, guide, and tool links across catalog routes."""
    page_urls, related_links, guide_url = _create_catalog_graph_routes()
    console_errors: list[str] = []
    console_warnings: list[str] = []
    page_errors: list[str] = []
    with chromium() as browser:
        page = browser.new_page(viewport={"width": 390, "height": 844})
        collect_console(page, console_errors, console_warnings)
        record_page_errors(page, page_errors)
        for path in page_urls:
            page.goto(f"{live_server.url}{path}", wait_until="networkidle")
            for link in related_links:
                expect(page.locator(f'a[href="{link}"]').first).to_be_visible()
            if path != guide_url:
                expect(page.locator(f'a[href="{guide_url}"]').first).to_be_visible()
            _assert_catalog_fits_widths(page)

        assert not page_errors
        assert not console_errors
        assert not console_warnings
