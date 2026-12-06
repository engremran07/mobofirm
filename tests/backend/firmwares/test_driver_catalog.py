"""Tests for driver catalog."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.blog.models import Post, PostSource, PostStatus
from apps.firmwares.chipsets import create_chipset_record
from apps.firmwares.driver_catalog import (
    drivers_for_brand,
    drivers_for_chipset,
    drivers_for_guide,
    drivers_for_model,
    drivers_for_tool,
    guides_for_driver,
    models_for_driver,
    models_for_tool,
    tools_for_brand,
    tools_for_driver,
    tools_for_model,
)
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
from apps.firmwares.sitemaps import (
    FirmwareDriversSitemap,
    FirmwareToolCategoriesSitemap,
    FirmwareToolsSitemap,
)
from apps.users.models import CustomUser

pytestmark = pytest.mark.django_db


@pytest.fixture(name="driver_scope")
def make_driver_scope():
    """Provide driver scope."""
    brand = Brand.objects.create(name="Acme", slug="acme")
    chipset = create_chipset_record(
        vendor="MediaTek",
        family="Helio",
        name="Helio G99",
        slug="mediatek-helio-g99",
    )
    variant_chipset = create_chipset_record(
        vendor="Qualcomm",
        family="Snapdragon",
        name="Snapdragon 680",
        slug="qualcomm-snapdragon-680",
    )
    model = Model.objects.create(
        brand=brand,
        name="Phone",
        slug="phone",
        chipset_ref=chipset,
    )
    Variant.objects.create(
        model=model,
        name="US",
        slug="us",
        model_code="AC-100-US",
        chipset_ref=variant_chipset,
    )
    return brand, chipset, variant_chipset, model


def make_driver(slug: str, **fields) -> DeviceDriver:
    """Make driver."""
    fields.setdefault("is_active", True)
    return DeviceDriver.objects.create(
        name=slug.replace("-", " ").title(),
        slug=slug,
        provider_name="Acme",
        source_url="https://support.example.test/drivers",
        **fields,
    )


def publish_guide(brand: Brand, model: Model | None, title: str):
    """Publish guide."""
    author = CustomUser.objects.create_user(
        username=f"author-{title}",
        email=f"{title}@example.test",
    )
    post = Post.objects.create(
        title=title,
        body="<p>Steps</p>",
        author=author,
        content_source=PostSource.AUTOMATED,
    )
    published_at = timezone.now() - timedelta(minutes=1)
    Post.objects.filter(pk=post.pk).update(
        status=PostStatus.PUBLISHED,
        is_published=True,
        publish_at=published_at,
        published_at=published_at,
    )
    template = FlashingGuideTemplate.objects.create(
        title_template=title,
        body_template="{steps}",
        guide_type=FlashingGuideTemplate.GuideType.STOCK_FLASH,
        brand=brand,
    )
    return GeneratedFlashingGuide.objects.create(
        template=template,
        post=post,
        brand=brand,
        model=model,
    )


def test_driver_scope_is_required_at_model_and_database_boundaries():
    """Driver scope is required at model and database boundaries."""
    with pytest.raises(ValidationError) as validation_error:
        DeviceDriver(
            name="Unscoped source",
            slug="unscoped-source",
            provider_name="Acme",
        ).full_clean()
    assert "brand" in validation_error.value.message_dict

    with pytest.raises(IntegrityError), transaction.atomic():
        DeviceDriver.objects.create(
            name="Unscoped source",
            slug="unscoped-source",
            provider_name="Acme",
        )


def test_driver_sources_require_https():
    """Driver sources require HTTPS."""
    brand = Brand.objects.create(name="Acme", slug="acme")
    driver = DeviceDriver(
        name="Acme driver",
        slug="acme-driver",
        provider_name="Acme",
        brand=brand,
        source_url="http://support.example.test/drivers",
    )

    with pytest.raises(ValidationError) as validation_error:
        driver.full_clean()
    assert "source_url" in validation_error.value.message_dict


def test_model_brand_and_chipset_matches_include_active_variant_scope(driver_scope):
    """Model brand and chipset matches include active variant scope."""
    brand, chipset, variant_chipset, model = driver_scope
    brand_source = make_driver("brand-source", brand=brand, chipset=None)
    chipset_source = make_driver("chipset-source", brand=None, chipset=variant_chipset)
    unrelated_source = make_driver(
        "unrelated-source",
        brand=None,
        chipset=create_chipset_record(
            vendor="Google",
            family="Tensor",
            name="Tensor G3",
            slug="google-tensor-g3",
        ),
    )

    assert set(drivers_for_model(model)) == {brand_source, chipset_source}
    assert set(drivers_for_brand(brand)) == {brand_source, chipset_source}
    assert set(drivers_for_chipset(variant_chipset)) == {chipset_source, brand_source}
    assert list(models_for_driver(chipset_source)) == [model]
    assert unrelated_source not in drivers_for_model(model)
    assert chipset not in {driver.chipset for driver in drivers_for_model(model)}


def test_guides_link_to_matching_drivers_in_both_directions(driver_scope):
    """Guides link to matching drivers in both directions."""
    brand, chipset, _variant_chipset, model = driver_scope
    driver = make_driver("helio-driver", brand=None, chipset=chipset)
    model_guide = publish_guide(brand, model, "Model guide")
    brand_guide = publish_guide(brand, None, "Brand guide")
    unrelated_guide = publish_guide(
        Brand.objects.create(name="Other", slug="other"),
        None,
        "Unrelated guide",
    )

    assert set(guides_for_driver(driver)) == {model_guide, brand_guide}
    assert set(drivers_for_guide(model_guide)) == {driver}
    assert driver in drivers_for_guide(brand_guide)
    assert unrelated_guide not in guides_for_driver(driver)


def test_driver_tool_links_derive_from_matching_brand_and_chipset_scope(driver_scope):
    """Driver tool links derive from matching brand and chipset scope."""
    brand, chipset, variant_chipset, _model = driver_scope
    category = FlashingToolCategory.objects.create(
        name="Chipset tools",
        slug="chipset-tools",
    )
    tool = FlashingTool.objects.create(
        category=category,
        name="Scoped Tool",
        slug="scoped-tool",
    )
    tool.supported_brands.add(brand)
    tool.chipsets.add(variant_chipset)
    brand_driver = make_driver("brand-usb-driver", brand=brand, chipset=None)
    chipset_driver = make_driver(
        "variant-chipset-driver", brand=None, chipset=variant_chipset
    )
    combined_driver = make_driver(
        "brand-chipset-driver", brand=brand, chipset=variant_chipset
    )
    unrelated_driver = make_driver("unrelated-chipset-driver", chipset=chipset)

    assert set(drivers_for_tool(tool)) == {
        brand_driver,
        chipset_driver,
        combined_driver,
    }
    assert list(tools_for_driver(brand_driver)) == [tool]
    assert list(tools_for_driver(chipset_driver)) == [tool]
    assert list(tools_for_driver(combined_driver)) == [tool]
    assert not tools_for_driver(unrelated_driver).exists()


def test_tool_catalog_respects_explicit_brand_scope_with_shared_chipset(driver_scope):
    """Tool catalog respects explicit brand scope with shared chipset."""
    from apps.firmwares.blog_automation import FirmwareBlogService

    brand, chipset, variant_chipset, model = driver_scope
    other_brand = Brand.objects.create(name="Other", slug="other")
    other_model = Model.objects.create(
        brand=other_brand, name="Other Phone", slug="other-phone", chipset_ref=chipset
    )
    category = FlashingToolCategory.objects.create(name="Tools", slug="tools")
    scoped = FlashingTool.objects.create(
        category=category, name="Scoped", slug="scoped"
    )
    scoped.supported_brands.add(other_brand)
    scoped.chipsets.add(chipset, variant_chipset)
    generic = FlashingTool.objects.create(
        category=category, name="Generic", slug="generic"
    )
    generic.chipsets.add(variant_chipset)
    brand_tool = FlashingTool.objects.create(
        category=category, name="Brand Tool", slug="brand-tool"
    )
    brand_tool.supported_brands.add(brand)

    assert set(tools_for_model(model)) == {generic, brand_tool}
    assert set(tools_for_brand(brand)) == {generic, brand_tool}
    assert set(models_for_tool(scoped)) == {other_model}
    assert set(models_for_tool(generic)) == {model}
    assert set(models_for_tool(brand_tool)) == {model}

    model_post = FirmwareBlogService.sync_model_post(model)
    brand_post = FirmwareBlogService.sync_brand_post(brand)
    assert model_post is not None and brand_post is not None
    for post in (model_post, brand_post):
        assert (
            reverse("firmwares:flashing_tool_detail", args=[generic.slug]) in post.body
        )
        assert (
            reverse("firmwares:flashing_tool_detail", args=[scoped.slug])
            not in post.body
        )

    driver = make_driver("late-driver", brand=brand)
    guide = publish_guide(brand, model, "Late guide")
    response = Client().get(model_post.get_absolute_url())
    assert response.status_code == 200
    content = response.content.decode()
    assert driver.get_absolute_url() in content
    assert guide.post.get_absolute_url() in content
    assert reverse("firmwares:flashing_tool_detail", args=[scoped.slug]) not in content


def test_model_post_has_a_guide_per_chipset_vendor_and_labels_brand_tools(
    driver_scope,
):
    """Model post has a guide per chipset vendor and labels brand tools."""
    from apps.firmwares.blog_automation import FirmwareBlogService

    brand, chipset, variant_chipset, model = driver_scope
    category = FlashingToolCategory.objects.create(name="Tools", slug="tools")
    brand_tool = FlashingTool.objects.create(
        category=category, name="Acme Suite", slug="acme-suite"
    )
    brand_tool.supported_brands.add(brand)

    post = FirmwareBlogService.sync_model_post(model)

    assert post is not None
    for used in (chipset, variant_chipset):
        assert f"How to flash firmware on Acme Phone ({used.display_name})" in post.body
    assert "Acme Suite</a> — " in post.body
    assert "Acme devices only" in post.body


def test_tool_detail_and_model_blog_render_driver_source_links(driver_scope):
    """Tool detail and model blog render driver source links."""
    from apps.firmwares.blog_automation import FirmwareBlogService

    brand, chipset, _variant_chipset, model = driver_scope
    category = FlashingToolCategory.objects.create(
        name="Chipset tools",
        slug="chipset-tools",
    )
    tool = FlashingTool.objects.create(
        category=category,
        name="Scoped Tool",
        slug="scoped-tool",
    )
    tool.supported_brands.add(brand)
    tool.chipsets.add(chipset)
    driver = make_driver("scoped-driver", brand=brand, chipset=chipset)

    response = Client().get(
        reverse("firmwares:flashing_tool_detail", kwargs={"slug": tool.slug})
    )
    driver_response = Client().get(
        reverse("firmwares:driver_detail", kwargs={"slug": driver.slug})
    )
    post = FirmwareBlogService.sync_model_post(model)
    assert post is not None

    assert response.status_code == 200
    assert driver.name in response.content.decode()
    assert driver_response.status_code == 200
    assert tool.name in driver_response.content.decode()
    assert driver.get_absolute_url() in post.body
    assert "all variants" in post.title.lower()


def test_chipset_vendor_model_firmware_and_guides_share_the_catalog_graph(
    driver_scope,
):
    """Chipset vendor model firmware and guides share the catalog graph."""
    from apps.firmwares.blog_automation import FirmwareBlogService
    from apps.firmwares.models import OfficialFirmware

    brand, _model_chipset, variant_chipset, model = driver_scope
    category = FlashingToolCategory.objects.create(
        name="Service tools",
        slug="service-tools",
    )
    tool = FlashingTool.objects.create(
        category=category,
        name="Variant Service Utility",
        slug="variant-service-utility",
    )
    tool.supported_brands.add(brand)
    tool.chipsets.add(variant_chipset)
    driver = make_driver(
        "variant-usb-source",
        brand=None,
        chipset=variant_chipset,
    )
    guide = publish_guide(brand, model, "Variant flashing guide")
    firmware = OfficialFirmware.objects.create(
        original_file_name="variant-firmware.zip",
        stored_file_path="/firmware/variant-firmware.zip",
        brand=brand,
        model=model,
        variant=model.variants.get(),
        is_verified=True,
    )
    model_post = FirmwareBlogService.sync_model_post(model)
    assert model_post is not None
    client = Client()

    vendor_response = client.get(variant_chipset.vendor.get_absolute_url())
    model_response = client.get(
        reverse(
            "firmwares:model_detail",
            kwargs={"brand_slug": brand.slug, "model_slug": model.slug},
        )
    )
    firmware_response = client.get(
        reverse(
            "firmwares:firmware_detail",
            kwargs={"firmware_type": "official", "firmware_id": firmware.pk},
        )
    )
    model_blog_response = client.get(model_post.get_absolute_url())
    guide_response = client.get(guide.post.get_absolute_url())

    shared_links = (
        variant_chipset.vendor.get_absolute_url(),
        driver.get_absolute_url(),
        reverse("firmwares:flashing_tool_detail", kwargs={"slug": tool.slug}),
    )
    for response in (
        vendor_response,
        model_response,
        firmware_response,
        model_blog_response,
        guide_response,
    ):
        assert response.status_code == 200
        body = response.content.decode()
        for expected_link in shared_links:
            assert expected_link in body
    for response in (
        vendor_response,
        model_response,
        firmware_response,
        model_blog_response,
    ):
        assert guide.post.get_absolute_url() in response.content.decode()

    assert "Variant Service Utility" in vendor_response.content.decode()
    assert "variant-firmware.zip" in vendor_response.content.decode()
    assert "Variant flashing guide" in vendor_response.content.decode()
    assert 'id="variant-us"' in model_response.content.decode()


def test_driver_directory_only_lists_active_sources_and_legacy_urls_redirect(
    driver_scope,
):
    """Driver directory only lists active sources and legacy URLs redirect."""
    brand, chipset, _variant_chipset, _model = driver_scope
    active = make_driver("active-source", brand=brand, chipset=None)
    make_driver("chipset-source", brand=None, chipset=chipset)
    make_driver("inactive-source", brand=brand, chipset=None, is_active=False)
    legacy_category = FlashingToolCategory.objects.create(
        name="OEM USB driver sources",
        slug="oem-usb-drivers",
    )
    legacy_tool = FlashingTool.objects.create(
        category=legacy_category,
        name="Legacy USB driver",
        slug="legacy-usb-driver",
    )

    client = Client()
    response = client.get(reverse("firmwares:driver_directory"))
    assert response.status_code == 200
    assert active.name in response.content.decode()
    assert "Inactive Source" not in response.content.decode()
    assert "Legacy USB driver" not in response.content.decode()

    brand_response = client.get(
        reverse("firmwares:driver_directory"),
        {"brand": brand.slug, "chipset": chipset.slug},
    )
    assert brand_response.status_code == 200
    assert "Active Source" in brand_response.content.decode()

    category_response = client.get(
        reverse("firmwares:flashing_category", kwargs={"slug": "oem-usb-drivers"})
    )
    assert category_response.status_code == 301
    assert category_response["Location"] == reverse("firmwares:driver_directory")

    tool_response = client.get(
        reverse(
            "firmwares:flashing_tool_detail",
            kwargs={"slug": legacy_tool.slug},
        )
    )
    assert tool_response.status_code == 301
    assert tool_response["Location"] == reverse("firmwares:driver_directory")


def test_staff_can_curate_driver_source_records(driver_scope):
    """Staff can curate driver source records."""
    brand, _chipset, _variant_chipset, _model = driver_scope
    driver = make_driver("admin-source", brand=brand, chipset=None)
    staff = CustomUser.objects.create_superuser(
        username="driver-admin",
        email="driver-admin@example.test",
        password="test-password",
    )
    client = Client()
    client.force_login(staff)

    changelist = client.get(reverse("admin:firmwares_devicedriver_changelist"))
    change_form = client.get(
        reverse("admin:firmwares_devicedriver_change", args=[driver.pk])
    )

    assert changelist.status_code == 200
    assert driver.name in changelist.content.decode()
    assert change_form.status_code == 200
    assert "Compatibility scope" in change_form.content.decode()


def test_sitemaps_separate_driver_pages_from_legacy_tool_entries():
    """Sitemaps separate driver pages from legacy tool entries."""
    brand = Brand.objects.create(name="Acme", slug="acme")
    active_driver = make_driver("active-source", brand=brand, chipset=None)
    make_driver("inactive-source", brand=brand, chipset=None, is_active=False)
    legacy_category = FlashingToolCategory.objects.create(
        name="OEM USB driver sources",
        slug="oem-usb-drivers",
    )
    legacy_tool = FlashingTool.objects.create(
        category=legacy_category,
        name="Legacy USB driver",
        slug="legacy-usb-driver",
    )

    assert list(FirmwareDriversSitemap().items()) == [active_driver]
    assert legacy_tool not in FirmwareToolsSitemap().items()
    assert all(
        category.slug != "oem-usb-drivers"
        for category in FirmwareToolCategoriesSitemap().items()
    )
