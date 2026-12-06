"""Generated flashing tool and guide categories (vendor, family, brand, OS).

Covers the sync service and its signals, derived tool/guide membership, the public
display rule (only categories with an active tool or published guide), the staff
console list and the seeded official OEM tools.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.sitemaps import Sitemap
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from apps.blog.models import Post, PostStatus
from apps.firmwares.chipsets import SUPPORTED_CHIPSET_VENDORS, create_chipset_record
from apps.firmwares.models import (
    Brand,
    DeviceDriver,
    FlashingGuideTemplate,
    FlashingTool,
    FlashingToolCategory,
    GeneratedFlashingGuide,
    Model,
    Variant,
)
from apps.firmwares.seed_data import OEM_USB_DRIVER_SEEDS, TOOLS
from apps.firmwares.sitemaps import FirmwareToolCategoriesSitemap
from apps.firmwares.tool_categories import (
    OS_TYPES,
    VENDOR_SPECS,
    CategoryIndex,
    deactivate_brand_category,
    ensure_brand_category,
    sync_reference_categories,
)
from apps.users.models import CustomUser

Kind = FlashingToolCategory.Kind
pytestmark = pytest.mark.django_db


@pytest.fixture(name="legacy")
def fixture_legacy():
    """Provide legacy."""
    return FlashingToolCategory.objects.create(name="Legacy", slug="legacy")


def make_tool(legacy, slug, **extra):
    """Make tool."""
    chipsets = extra.pop("chipsets", ())
    brands = extra.pop("brands", ())
    tool = FlashingTool.objects.create(
        category=legacy, name=slug.title(), slug=slug, **extra
    )
    tool.chipsets.add(*chipsets)
    tool.supported_brands.add(*brands)
    return tool


def make_chipset(vendor, family, name):
    """Make chipset."""
    return create_chipset_record(
        vendor=vendor,
        family=family,
        name=name,
        slug=slugify(f"{vendor} {name}"),
    )


def publish_guide(brand, model=None, title="Guide"):
    """Publish guide."""
    author = CustomUser.objects.create_user(
        username=f"author-{title}-{brand.slug}", email=f"{title}-{brand.slug}@x.test"
    )
    post = Post.objects.create(title=title, body="<p>Body</p>", author=author)
    Post.objects.filter(pk=post.pk).update(
        status=PostStatus.PUBLISHED,
        is_published=True,
        publish_at=timezone.now() - timedelta(minutes=1),
        published_at=timezone.now() - timedelta(minutes=1),
    )
    template = FlashingGuideTemplate.objects.create(
        title_template=title,
        body_template="{steps}",
        guide_type=FlashingGuideTemplate.GuideType.STOCK_FLASH,
        brand=brand,
    )
    return GeneratedFlashingGuide.objects.create(
        template=template, post=post, brand=brand, model=model
    )


class TestSync:
    """Sync tests."""

    def test_one_category_per_allow_listed_vendor_with_families_as_children(self):
        """One category per allow listed vendor with families as children."""
        report = sync_reference_categories()

        vendors = FlashingToolCategory.objects.filter(kind=Kind.CHIPSET_VENDOR)
        assert {cat.vendor for cat in vendors} == set(SUPPORTED_CHIPSET_VENDORS)
        assert {spec.vendor for spec in VENDOR_SPECS} == set(SUPPORTED_CHIPSET_VENDORS)
        mediatek = vendors.get(vendor="MediaTek")
        assert {c.family for c in mediatek.children.all()} == {
            "Helio",
            "Dimensity",
            "Kompanio",
        }
        assert {c.name for c in vendors.get(vendor="Unisoc").children.all()} == {
            "Unisoc T-series",
            "Unisoc Spreadtrum",
            "Unisoc RDA",
        }
        assert vendors.get(vendor="Apple").children.count() == 2
        assert vendors.get(vendor="Qualcomm").children.get().family == "Snapdragon"
        generated_kinds = (
            Kind.CHIPSET_VENDOR,
            Kind.CHIPSET_FAMILY,
            Kind.OS_TYPE,
            Kind.BRAND,
        )
        assert all(
            category.is_auto
            for category in FlashingToolCategory.objects.filter(
                kind__in=generated_kinds
            )
        )
        assert (
            report.created
            == FlashingToolCategory.objects.filter(kind__in=generated_kinds).count()
        )

    def test_os_categories_are_only_the_supported_systems(self):
        """OS categories are only the supported systems."""
        sync_reference_categories()
        keys = set(
            FlashingToolCategory.objects.filter(kind=Kind.OS_TYPE).values_list(
                "os_key", flat=True
            )
        )
        assert keys == {key for key, *_ in OS_TYPES} == {"android", "ios"}

    def test_sync_is_idempotent_and_keeps_staff_edits(self):
        """Sync is idempotent and keeps staff edits."""
        sync_reference_categories()
        category = FlashingToolCategory.objects.get(slug="chipsets-mediatek")
        category.description = "Edited by staff"
        category.save()
        before = FlashingToolCategory.objects.count()

        report = sync_reference_categories()

        assert FlashingToolCategory.objects.count() == before
        assert report.created == 0 and report.updated == 0
        category.refresh_from_db()
        assert category.description != "" and category.is_auto

    def test_legacy_categories_keep_working(self, legacy):
        """Legacy categories keep working."""
        sync_reference_categories()
        legacy.refresh_from_db()
        assert (legacy.kind, legacy.is_auto, legacy.parent) == (
            Kind.GENERAL,
            False,
            None,
        )

    def test_a_name_taken_by_a_manual_category_gets_a_suffix(self):
        """A name taken by a manual category gets a suffix."""
        FlashingToolCategory.objects.create(name="MediaTek chipsets", slug="manual-mt")
        sync_reference_categories()
        auto = FlashingToolCategory.objects.get(slug="chipsets-mediatek")
        assert auto.name == "MediaTek chipsets (2)"

    def test_the_seed_command_is_additive(self, capsys):
        """The seed command is additive."""
        call_command("seed_tool_categories", "--confirm")
        first = FlashingToolCategory.objects.count()
        call_command("seed_tool_categories", "--confirm")
        assert FlashingToolCategory.objects.count() == first
        assert "created" in capsys.readouterr().out


class TestBrandCategories:
    """Brand categories tests."""

    def test_saving_a_brand_creates_its_category_without_posts_or_shares(self):
        """Saving a brand creates its category without posts or shares."""
        brand = Brand.objects.create(name="Acme", slug="acme")

        category = FlashingToolCategory.objects.get(kind=Kind.BRAND, brand=brand)
        assert (category.slug, category.name, category.is_auto) == (
            "brand-acme",
            "Acme",
            True,
        )
        assert Post.objects.filter(title__icontains="tool categor").count() == 0

    def test_renaming_a_brand_keeps_the_category_and_the_old_slug_redirects(self):
        """Renaming a brand keeps the category and the old slug redirects."""
        brand = Brand.objects.create(name="Acme", slug="acme")
        category = FlashingToolCategory.objects.get(brand=brand)
        tool = make_tool(
            FlashingToolCategory.objects.create(name="L", slug="l"), "acme-tool"
        )
        tool.supported_brands.add(brand)

        brand.name, brand.slug = "Acme Mobile", "acme-mobile"
        brand.save()

        category.refresh_from_db()
        assert (category.slug, category.name) == ("brand-acme-mobile", "Acme Mobile")
        assert category.slug_history == ["brand-acme"]
        response = Client().get(
            reverse("firmwares:flashing_category", kwargs={"slug": "brand-acme"})
        )
        assert response.status_code == 301
        assert response["Location"] == category.get_absolute_url()
        assert FlashingToolCategory.objects.filter(kind=Kind.BRAND).count() == 1

    def test_deleting_a_brand_deactivates_its_category_and_a_new_one_reuses_it(self):
        """Deleting a brand deactivates its category and a new one reuses it."""
        brand = Brand.objects.create(name="Acme", slug="acme")
        category = FlashingToolCategory.objects.get(brand=brand)

        brand.delete()

        category.refresh_from_db()
        assert category.is_active is False and category.brand_id is None
        again = Brand.objects.create(name="Acme", slug="acme")
        category.refresh_from_db()
        assert (category.brand_id, category.is_active) == (again.pk, True)
        assert FlashingToolCategory.objects.filter(kind=Kind.BRAND).count() == 1

    def test_deactivate_helper_never_deletes(self):
        """Deactivate helper never deletes."""
        brand = Brand.objects.create(name="Acme", slug="acme")
        assert deactivate_brand_category(brand) == 1
        assert FlashingToolCategory.objects.filter(brand=brand).exists()
        ensure_brand_category(brand)
        assert FlashingToolCategory.objects.filter(kind=Kind.BRAND).count() == 1

    def test_a_chipset_of_a_supported_vendor_creates_its_vendor_categories(self):
        """A chipset of a supported vendor creates its vendor categories."""
        make_chipset("Qualcomm", "Snapdragon", "Snapdragon 680")
        assert FlashingToolCategory.objects.filter(
            kind=Kind.CHIPSET_VENDOR, vendor="Qualcomm"
        ).exists()


class TestMembership:
    """Membership tests."""

    def test_a_tool_belongs_to_the_categories_of_its_chipsets_brands_and_os(
        self, legacy
    ):
        """A tool belongs to the categories of its chipsets brands and OS."""
        sync_reference_categories()
        brand = Brand.objects.create(name="Acme", slug="acme")
        chipset = make_chipset("MediaTek", "Helio", "Helio G99")
        tool = make_tool(legacy, "mtk-tool", chipsets=[chipset], brands=[brand])

        index = CategoryIndex.build()

        def ids(slug):
            return index.tool_ids(FlashingToolCategory.objects.get(slug=slug))

        assert tool.pk in ids("chipsets-mediatek")
        assert tool.pk in ids("chipsets-mediatek-helio")
        assert tool.pk not in ids("chipsets-mediatek-dimensity")
        assert tool.pk in ids("brand-acme")
        assert tool.pk in ids("os-android") and tool.pk not in ids("os-ios")
        assert tool.pk in ids("legacy")

    def test_apple_tools_belong_to_ios(self, legacy):
        """Apple tools belong to ios."""
        sync_reference_categories()
        apple = Brand.objects.create(name="Apple", slug="apple")
        tool = make_tool(legacy, "finder", brands=[apple])
        index = CategoryIndex.build()
        ios = FlashingToolCategory.objects.get(slug="os-ios")
        android = FlashingToolCategory.objects.get(slug="os-android")
        assert tool.pk in index.tool_ids(ios)
        assert tool.pk not in index.tool_ids(android)

    def test_inactive_tools_are_not_members(self, legacy):
        """Inactive tools are not members."""
        sync_reference_categories()
        make_tool(legacy, "off", is_active=False)
        index = CategoryIndex.build()
        assert (
            index.tool_ids(FlashingToolCategory.objects.get(slug="os-android")) == set()
        )

    def test_published_guides_join_brand_vendor_and_os_categories(self):
        """Published guides join brand vendor and OS categories."""
        sync_reference_categories()
        apple = Brand.objects.create(name="Apple", slug="apple")
        guide = publish_guide(apple)
        draft_brand = Brand.objects.create(name="Draft", slug="draft")
        draft = publish_guide(draft_brand, title="Draft")
        Post.objects.filter(pk=draft.post_id).update(status=PostStatus.DRAFT)

        index = CategoryIndex.build()

        def guides(slug):
            return index.guide_ids(FlashingToolCategory.objects.get(slug=slug))

        assert guide.pk in guides("brand-apple")
        assert guide.pk in guides("chipsets-apple")
        assert guide.pk in guides("os-ios") and guide.pk not in guides("os-android")
        assert draft.pk not in guides("brand-draft")
        assert draft.pk not in guides("os-android")

    def test_a_model_chipset_decides_the_guide_vendor(self):
        """A model chipset decides the guide vendor."""
        sync_reference_categories()
        brand = Brand.objects.create(name="Acme", slug="acme")
        chipset = make_chipset("Qualcomm", "Snapdragon", "Snapdragon 680")
        model = Model.objects.create(
            brand=brand, name="Phone", slug="phone", chipset_ref=chipset
        )
        guide = publish_guide(brand, model)
        index = CategoryIndex.build()
        family = FlashingToolCategory.objects.get(slug="chipsets-qualcomm-snapdragon")
        assert guide.pk in index.guide_ids(family)

    def test_unscoped_chipset_tools_derive_brand_from_active_model_and_variant(self):
        """Unscoped chipset tools derive brand from active model and variant."""
        sync_reference_categories()
        acme = Brand.objects.create(name="Acme", slug="acme")
        rival = Brand.objects.create(name="Rival", slug="rival")
        model_chip = make_chipset("MediaTek", "Helio", "Helio G99")
        variant_chip = make_chipset("Qualcomm", "Snapdragon", "Snapdragon 680")
        model = Model.objects.create(
            brand=acme, name="Phone", slug="phone", chipset_ref=model_chip
        )
        Variant.objects.create(
            model=model,
            name="Global",
            slug="global",
            chipset_ref=variant_chip,
        )
        Model.objects.create(
            brand=rival,
            name="Inactive",
            slug="inactive",
            chipset_ref=model_chip,
            is_active=False,
        )
        inferred = make_tool(
            FlashingToolCategory.objects.create(name="Unscoped", slug="unscoped"),
            "unscoped-tool",
            chipsets=[model_chip, variant_chip],
        )
        restricted = make_tool(
            FlashingToolCategory.objects.create(name="Restricted", slug="restricted"),
            "restricted-tool",
            chipsets=[model_chip],
            brands=[rival],
        )

        index = CategoryIndex.build()
        acme_category = FlashingToolCategory.objects.get(slug="brand-acme")
        rival_category = FlashingToolCategory.objects.get(slug="brand-rival")

        assert inferred.pk in index.tool_ids(acme_category)
        assert restricted.pk not in index.tool_ids(acme_category)
        assert inferred.pk not in index.tool_ids(rival_category)
        assert restricted.pk in index.tool_ids(rival_category)


class TestPublicDisplay:
    """Public display tests."""

    def test_brand_page_includes_exact_unscoped_chipset_tools_only(self):
        """Brand page includes exact unscoped chipset tools only."""
        acme = Brand.objects.create(name="Acme", slug="acme")
        rival = Brand.objects.create(name="Rival", slug="rival")
        chipset = make_chipset("MediaTek", "Helio", "Helio G99")
        Model.objects.create(
            brand=acme, name="Phone", slug="phone", chipset_ref=chipset
        )
        legacy = FlashingToolCategory.objects.create(name="Legacy", slug="legacy")
        inferred = make_tool(legacy, "inferred-tool", chipsets=[chipset])
        restricted = make_tool(
            legacy, "restricted-tool", chipsets=[chipset], brands=[rival]
        )

        response = Client().get(
            reverse("firmwares:brand_detail", kwargs={"slug": acme.slug})
        )

        assert response.status_code == 200
        assert inferred in response.context["tools"]
        assert restricted not in response.context["tools"]

    def test_hub_lists_only_categories_with_content_and_hides_empty_ones(self, legacy):
        """Hub lists only categories with content and hides empty ones."""
        sync_reference_categories()
        brand = Brand.objects.create(name="Acme", slug="acme")
        Brand.objects.create(name="Lonely", slug="lonely")
        chipset = make_chipset("MediaTek", "Helio", "Helio G99")
        make_tool(legacy, "mtk-tool", chipsets=[chipset], brands=[brand])

        html = Client().get(reverse("firmwares:flashing_tools")).content.decode()

        assert "data-browse-categories" in html
        assert "Browse by chipset and system" in html
        assert 'data-browse-group="chipset"' in html
        assert 'data-browse-group="operating-system"' in html
        assert 'id="tool-brand"' in html
        assert 'href="/firmwares/tools/category/chipsets-mediatek/"' in html
        assert 'href="/firmwares/tools/category/chipsets-mediatek-helio/"' in html
        assert 'href="/firmwares/tools/category/os-android/"' in html
        assert "chipsets-mediatek-dimensity" not in html
        assert "chipsets-qualcomm" not in html
        assert "brand-lonely" not in html
        assert "category/os-ios" not in html

    def test_the_hub_has_no_browse_block_without_any_content(self):
        """The hub has no browse block without any content."""
        sync_reference_categories()
        html = Client().get(reverse("firmwares:flashing_tools")).content.decode()
        assert "data-browse-categories" not in html

    def test_an_empty_category_returns_404(self, legacy):
        """An empty category returns 404."""
        sync_reference_categories()
        make_tool(legacy, "t")
        response = Client().get(
            reverse("firmwares:flashing_category", kwargs={"slug": "chipsets-qualcomm"})
        )
        assert response.status_code == 404

    def test_an_empty_family_redirects_to_its_listed_parent(self, legacy):
        """An empty family redirects to its listed parent."""
        sync_reference_categories()
        chipset = make_chipset("MediaTek", "Helio", "Helio G99")
        make_tool(legacy, "t", chipsets=[chipset])
        response = Client().get(
            reverse(
                "firmwares:flashing_category",
                kwargs={"slug": "chipsets-mediatek-dimensity"},
            )
        )
        assert response.status_code == 302
        assert response["Location"].endswith("/chipsets-mediatek/")

    def test_a_category_page_lists_its_tools_children_and_guides(self, legacy):
        """A category page lists its tools children and guides."""
        sync_reference_categories()
        chipset = make_chipset("MediaTek", "Helio", "Helio G99")
        make_tool(legacy, "mtk-tool", chipsets=[chipset])
        make_tool(legacy, "other-tool")
        html = (
            Client()
            .get(
                reverse(
                    "firmwares:flashing_category", kwargs={"slug": "chipsets-mediatek"}
                )
            )
            .content.decode()
        )
        assert "Mtk-Tool" in html and "Other-Tool" not in html
        assert "MediaTek Helio" in html
        assert "MediaTek Dimensity" not in html

    def test_a_category_with_only_a_published_guide_is_public(self):
        """A category with only a published guide is public."""
        sync_reference_categories()
        apple = Brand.objects.create(name="Apple", slug="apple")
        publish_guide(apple)
        response = Client().get(
            reverse("firmwares:flashing_category", kwargs={"slug": "brand-apple"})
        )
        assert response.status_code == 200
        assert "1 guide" in response.content.decode()

    def test_an_inactive_category_is_not_public(self, legacy):
        """An inactive category is not public."""
        sync_reference_categories()
        make_tool(legacy, "t")
        FlashingToolCategory.objects.filter(slug="os-android").update(is_active=False)
        response = Client().get(
            reverse("firmwares:flashing_category", kwargs={"slug": "os-android"})
        )
        assert response.status_code == 404

    def test_the_guides_page_filters_by_category(self):
        """The guides page filters by category."""
        sync_reference_categories()
        apple = Brand.objects.create(name="Apple", slug="apple")
        acme = Brand.objects.create(name="Acme", slug="acme")
        publish_guide(apple, title="Apple restore")
        publish_guide(acme, title="Acme flash")
        client = Client()
        html = client.get(
            reverse("firmwares:flashing_guides"), {"category": "brand-apple"}
        ).content.decode()
        assert "Apple restore" in html and "Acme flash" not in html
        assert 'name="category"' in html
        unknown = client.get(
            reverse("firmwares:flashing_guides"), {"category": "chipsets-rockchip"}
        ).content.decode()
        assert "Apple restore" in unknown and "Acme flash" in unknown

    def test_the_sitemap_lists_only_public_categories(self, legacy):
        """The sitemap lists only public categories."""
        sync_reference_categories()
        chipset = make_chipset("MediaTek", "Helio", "Helio G99")
        make_tool(legacy, "t", chipsets=[chipset])
        sitemap = FirmwareToolCategoriesSitemap()
        assert isinstance(sitemap, Sitemap)
        urls = {sitemap.location(item) for item in sitemap.items()}
        assert "/firmwares/tools/category/chipsets-mediatek/" in urls
        assert "/firmwares/tools/category/os-android/" in urls
        assert not any("qualcomm" in url or "rockchip" in url for url in urls)

    def test_the_seo_registry_exposes_the_category_sitemap(self):
        """The SEO registry exposes the category sitemap."""
        from apps.seo.sitemap_registry import get_raw_sitemaps

        assert get_raw_sitemaps()["tool-categories"] is FirmwareToolCategoriesSitemap


class TestConsole:
    """Console tests."""

    def staff_client(self):
        """Return staff client."""
        user = CustomUser.objects.create_superuser(
            username="cat-admin", email="cat-admin@example.test", password="x"
        )
        client = Client()
        client.force_login(user)
        return client

    def test_the_list_shows_kind_parent_auto_counts_and_the_empty_flag(self, legacy):
        """The list shows kind parent auto counts and the empty flag."""
        sync_reference_categories()
        chipset = make_chipset("MediaTek", "Helio", "Helio G99")
        make_tool(legacy, "mtk-tool", chipsets=[chipset])

        response = self.staff_client().get(
            reverse("admin:firmwares_flashingtoolcategory_changelist")
        )

        html = response.content.decode()
        assert response.status_code == 200
        assert "Chipset vendor" in html and "Chipset family" in html
        assert "auto" in html and "Empty" in html.title() or "empty" in html
        assert "MediaTek Helio" in html

    @pytest.mark.parametrize("value", ["empty", "used"])
    def test_the_content_filter_splits_empty_from_used(self, legacy, value):
        """The content filter splits empty from used."""
        sync_reference_categories()
        chipset = make_chipset("MediaTek", "Helio", "Helio G99")
        make_tool(legacy, "mtk-tool", chipsets=[chipset])
        response = self.staff_client().get(
            reverse("admin:firmwares_flashingtoolcategory_changelist"),
            {"content": value},
        )
        names = {row.name for row in response.context["cl"].result_list}
        assert ("MediaTek chipsets" in names) == (value == "used")
        assert ("Qualcomm chipsets" in names) == (value == "empty")

    def test_generated_sources_are_read_only_on_the_change_form(self):
        """Generated sources are read only on the change form."""
        sync_reference_categories()
        category = FlashingToolCategory.objects.get(slug="chipsets-apple")
        response = self.staff_client().get(
            reverse("admin:firmwares_flashingtoolcategory_change", args=[category.pk])
        )
        assert response.status_code == 200
        form = response.context["adminform"].form
        assert "vendor" not in form.fields and "kind" not in form.fields

    def test_the_console_nav_says_service_engineering(self):
        """The console nav says service engineering."""
        from apps.core.admin_nav_catalog import NAV_GROUPS

        assert "Service / Engineering" in repr(NAV_GROUPS)
        assert "'Engineering'" not in repr(NAV_GROUPS)


class TestOfficialOemTools:
    """Official OEM tools tests."""

    NEW = ("lenovo-motorola-lmsa", "sony-xperia-companion", "asus-flash-tool")

    def test_oem_tools_have_no_mirrors_cracks_or_bypass(self):
        """OEM tools have no mirrors cracks or bypass."""
        for tool in TOOLS:
            text = f"{tool.name} {tool.description}".lower()
            assert tool.tool_type != FlashingTool.ToolType.CRACK
            assert "frp" not in tool.name.lower() and "bypass tool" not in text
            assert "activation lock" not in tool.name.lower()

    def test_unverified_downloads_are_stored_without_a_download_url(self):
        """Unverified downloads are stored without a download URL."""
        by_slug = {tool.slug: tool for tool in TOOLS}
        for slug in self.NEW:
            tool = by_slug[slug]
            assert tool.tool_type == FlashingTool.ToolType.OEM
            assert tool.download_url == ""
            assert tool.official_url.startswith("https://")
            assert tool.requirements and tool.instructions and tool.brands

    def test_oem_usb_driver_entries_are_official_https_sources_only(self):
        """Only include source pages, not unverified driver binaries."""
        assert all(tool.category != "oem-usb-drivers" for tool in TOOLS), (
            "Driver references must not be seeded as flashing tools."
        )
        assert {seed.slug for seed in OEM_USB_DRIVER_SEEDS} == {
            "acer-usb-driver-source",
            "alcatel-usb-driver-source",
            "asus-usb-driver-source",
            "dell-usb-driver-source",
            "fcnt-usb-driver-source",
            "google-usb-driver",
            "htc-usb-driver-source",
            "huawei-usb-driver-source",
            "kyocera-usb-driver-source",
            "lenovo-usb-driver-source",
            "lg-usb-driver-source",
            "motorola-usb-driver-source",
            "samsung-usb-driver",
            "sony-usb-driver-source",
            "toshiba-usb-driver-source",
            "xiaomi-usb-driver-source",
        }
        for driver in OEM_USB_DRIVER_SEEDS:
            assert driver.source_url.startswith("https://")
            assert driver.platform == DeviceDriver.Platform.WINDOWS
            assert driver.source_type == DeviceDriver.SourceType.OEM
            assert driver.brands
            assert driver.description

    def test_seeding_adds_the_tools_categories_and_links_additively(self):
        """Seeding adds the tools categories and links additively."""
        for driver_seed in OEM_USB_DRIVER_SEEDS:
            for brand_slug in driver_seed.brands:
                Brand.objects.get_or_create(
                    slug=brand_slug, defaults={"name": brand_slug}
                )

        call_command("seed_flashing_tools", "--confirm")
        first = FlashingTool.objects.count()
        call_command("seed_flashing_tools", "--confirm")

        assert FlashingTool.objects.count() == first == len(TOOLS)
        assert not FlashingTool.objects.filter(
            category__slug="oem-usb-drivers", is_active=True
        ).exists()
        assert FlashingToolCategory.objects.filter(
            kind=Kind.CHIPSET_VENDOR
        ).count() == len(SUPPORTED_CHIPSET_VENDORS)
        for slug in self.NEW:
            assert FlashingTool.objects.get(slug=slug).download_url == ""
        expected_driver_slugs = {
            driver_seed.slug
            if len(driver_seed.brands) == 1
            else f"{driver_seed.slug}-{brand_slug}"
            for driver_seed in OEM_USB_DRIVER_SEEDS
            for brand_slug in driver_seed.brands
        }
        assert (
            set(
                DeviceDriver.objects.filter(is_active=True).values_list(
                    "slug", flat=True
                )
            )
            == expected_driver_slugs
        )
        assert DeviceDriver.objects.count() == len(expected_driver_slugs)
        odin = FlashingTool.objects.get(slug="odin")
        assert odin.tool_type != FlashingTool.ToolType.OEM
        assert "community" in odin.description

    def test_seeding_retires_legacy_driver_tool_after_replacement_exists(self):
        """Seeding retires legacy driver tool after replacement exists."""
        brand = Brand.objects.create(name="Google", slug="google")
        legacy_category = FlashingToolCategory.objects.create(
            name="OEM USB driver sources",
            slug="oem-usb-drivers",
        )
        legacy_tool = FlashingTool.objects.create(
            category=legacy_category,
            name="Google USB Driver",
            slug="google-usb-driver",
            official_url="https://developer.android.com/studio/run/win-usb",
            tool_type=FlashingTool.ToolType.OEM,
        )
        legacy_tool.supported_brands.add(brand)

        call_command("seed_flashing_tools", "--confirm")

        legacy_tool.refresh_from_db()
        assert not legacy_tool.is_active
        assert DeviceDriver.objects.get(
            slug="google-usb-driver", brand=brand, is_active=True
        )
