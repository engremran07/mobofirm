"""My contributions: downloads, firmware contributions, quota, filters, pagination and access control.

The pages were "My files" at ``/files/``; the legacy names are covered in
``test_my_contributions.py``. Here ``reverse`` maps the legacy names to the new pages so
the original behaviour tests keep running against ``/contributions/``.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse as _reverse
from django.utils import timezone

from apps.core.models import AppRegistry
from apps.firmwares.access import record_served_download
from apps.firmwares.models import (
    Brand,
    Model,
    OfficialFirmware,
    ServedDownload,
    Variant,
)
from apps.shop import entitlements, services
from apps.shop.models import PackageTier, ShopSettings, WindowKind

pytestmark = pytest.mark.django_db

PASSWORD = "Pass-12345!"
# Downloads are only counted for firmware with a verified size.
FILE_SIZE = 64 * 1024 * 1024
PAGES = {
    "library:my_files": "contributions:downloads",
    "library:my_uploads": "contributions:firmware",
    "library:my_quota": "contributions:quota",
}


def reverse(name: str, *args: Any, **kwargs: Any) -> str:
    """Return reverse."""
    return _reverse(PAGES.get(name, name), *args, **kwargs)


def text(response: Any) -> str:
    """Return text."""
    return response.content.decode()


@pytest.fixture(name="make_user")
def make_user_fixture(django_user_model: Any) -> Callable[..., Any]:
    """Provide a user factory."""

    def build(username: str) -> Any:
        return django_user_model.objects.create_user(
            username=username,
            email=f"{username}@example.com",
            password=PASSWORD,
            email_verified_at=timezone.now(),
        )

    return build


@pytest.fixture(name="owner")
def owner_fixture(make_user: Callable[..., Any]) -> Any:
    """Provide owner."""
    return make_user("library_owner")


@pytest.fixture(name="stranger")
def stranger_fixture(make_user: Callable[..., Any]) -> Any:
    """Provide stranger."""
    return make_user("library_stranger")


@pytest.fixture(name="owner_client")
def owner_client_fixture(owner: Any) -> Client:
    """Provide owner client."""
    client = Client()
    client.force_login(owner)
    return client


@pytest.fixture(name="default_tier", autouse=True)
def default_tier_fixture() -> PackageTier:
    """The free package every library page resolves its quota from."""
    return PackageTier.objects.create(
        name="Free",
        slug="free",
        is_default=True,
        duration_days=0,
        window=WindowKind.DAY,
        limit_files=5,
        fair_monthly_files=20,
        applies_to_paid=True,
    )


@pytest.fixture(name="make_device")
def make_device_fixture() -> Callable[..., tuple[Brand, Model, Variant]]:
    """Provide a device factory."""

    def build(brand_name: str = "Acme") -> tuple[Brand, Model, Variant]:
        brand, _ = Brand.objects.get_or_create(
            slug=brand_name.lower(), defaults={"name": brand_name}
        )
        model, _ = Model.objects.get_or_create(
            brand=brand, slug="phone-one", defaults={"name": "Phone One"}
        )
        variant, _ = Variant.objects.get_or_create(
            model=model, slug="global", defaults={"name": "Global"}
        )
        return brand, model, variant

    return build


@pytest.fixture(name="make_served")
def make_served_fixture(
    make_device: Callable[..., tuple[Brand, Model, Variant]],
) -> Callable[..., OfficialFirmware]:
    """Create a firmware file and record it as served to ``user``."""
    counter = iter(range(1, 1000))

    def build(
        user: Any,
        *,
        name: str | None = None,
        tier: str = "free",
        price: str | None = None,
        charged: bool = False,
        brand: str = "Acme",
        served_at: datetime | None = None,
        is_active: bool = True,
    ) -> OfficialFirmware:
        brand_row, model, variant = make_device(brand)
        number = next(counter)
        file_name = name or f"served-{number}.zip"
        firmware = OfficialFirmware.objects.create(
            original_file_name=file_name,
            stored_file_path=f"/firmware/{file_name}",
            brand=brand_row,
            model=model,
            variant=variant,
            is_verified=True,
            is_active=is_active,
            access_tier=tier,
            approved_price=Decimal(price) if price else None,
            file_size=FILE_SIZE,
        )
        row = record_served_download(user, firmware, tier=tier, charged_quota=charged)
        assert row is not None
        if served_at is not None:
            ServedDownload.objects.filter(pk=row.pk).update(
                served_at=served_at, last_served_at=served_at
            )
        return firmware

    return build


class TestRoutes:
    """Routes tests."""

    def test_urls_live_under_contributions(self):
        """URLs live under contributions."""
        assert _reverse("contributions:hub") == "/contributions/"
        assert _reverse("contributions:firmware") == "/contributions/firmware/"
        assert _reverse("contributions:blog") == "/contributions/blog/"
        assert _reverse("contributions:downloads") == "/contributions/downloads/"
        assert _reverse("contributions:quota") == "/contributions/quota/"

    def test_personal_storage_no_longer_exists(self, owner_client):
        """Personal storage no longer exists."""
        for path in ("/files/storage/", "/files/s/abc/"):
            assert owner_client.get(path).status_code == 404, path

    def test_pages_require_login(self, client):
        """Pages require login."""
        for name in ("hub", "firmware", "blog", "downloads", "quota"):
            response = client.get(_reverse(f"contributions:{name}"))
            assert response.status_code == 302, name

    def test_nav_labels_the_link_my_contributions(self, owner_client):
        """Nav labels the link my contributions."""
        page = text(owner_client.get(reverse("library:my_files")))

        assert 'href="/contributions/"' in page
        assert ">My contributions</a>" in page
        assert ">My files<" not in page

    def test_tabs_offer_every_contribution_section(self, owner_client):
        """Tabs offer every contribution section."""
        for name in ("hub", "firmware", "blog", "downloads", "quota"):
            page = text(owner_client.get(_reverse(f"contributions:{name}")))
            assert "Personal storage" not in page, name
            assert "/files/storage/" not in page, name
            assert 'href="/contributions/quota/"' in page, name
            assert 'href="/contributions/blog/"' in page, name
            assert "Firmware contributions" in page, name


class TestLibrary:
    """Library tests."""

    def test_lists_every_served_tier_with_badges(
        self, owner, owner_client, make_served
    ):
        """Lists every served tier with badges."""
        gold = PackageTier.objects.create(
            name="Gold",
            slug="gold",
            price=Decimal("9.00"),
            duration_days=30,
            bandwidth_enabled=False,
            limit_devices=False,
            applies_to_featured=True,
            applies_to_paid=True,
        )
        services.activate_package(owner, gold)
        make_served(owner, name="free.zip")
        make_served(owner, tier="paid", price="7.50", charged=True, name="paid.zip")
        make_served(owner, tier="featured", charged=True, name="featured.zip")

        page = text(owner_client.get(reverse("library:my_files")))

        for name in ("free.zip", "paid.zip", "featured.zip"):
            assert name in page
        assert "Paid · counted in quota" in page
        assert "Featured · counted in quota" in page
        assert "USD 7.50" in page

    def test_redownload_goes_through_the_download_gate_never_a_file_url(
        self, owner, owner_client, make_served
    ):
        """Redownload goes through the download gate never a file URL."""
        firmware = make_served(owner, tier="paid", price="7.50", charged=True)

        page = text(owner_client.get(reverse("library:my_files")))

        gate = reverse(
            "firmwares:firmware_download",
            kwargs={"firmware_type": "official", "firmware_id": firmware.pk},
        )
        assert f'href="{gate}"' in page
        assert "/media/" not in page
        assert firmware.stored_file_path not in page

    def test_unpublished_files_have_no_download_button(
        self, owner, owner_client, make_served
    ):
        """Unpublished files have no download button."""
        make_served(owner, name="gone.zip", is_active=False)

        page = text(owner_client.get(reverse("library:my_files")))

        assert "gone.zip" in page
        assert "No longer available" in page
        assert "Download again" not in page

    def test_empty_library_says_so(self, owner_client):
        """Empty library says so."""
        page = text(owner_client.get(reverse("library:my_files")))

        assert "Nothing in your library yet" in page

    def test_idor_other_users_files_never_appear(
        self, owner, stranger, owner_client, make_served
    ):
        """Idor other users files never appear."""
        make_served(stranger, name="strangers-secret.zip", tier="paid", price="9.00")
        make_served(owner, name="mine.zip")

        page = text(owner_client.get(reverse("library:my_files")))
        filtered = text(owner_client.get(reverse("library:my_files"), {"q": "secret"}))

        assert "mine.zip" in page
        assert "strangers-secret" not in page
        assert "strangers-secret" not in filtered
        assert "No files match" in filtered

    def test_filters_by_tier_brand_search_and_date(
        self, owner, owner_client, make_served
    ):
        """Filters by tier brand search and date."""
        ShopSettings.objects.update_or_create(
            pk=1, defaults={"free_redownload_window_days": 0}
        )
        old = timezone.now() - timedelta(days=40)
        make_served(owner, name="alpha-free.zip", brand="Acme")
        make_served(
            owner,
            name="beta-paid.zip",
            brand="Zeta",
            tier="paid",
            price="5.00",
            charged=True,
        )
        make_served(owner, name="gamma-old.zip", brand="Acme", served_at=old)
        url = reverse("library:my_files")

        by_tier = text(owner_client.get(url, {"tier": "paid"}))
        by_brand = text(owner_client.get(url, {"brand": "zeta"}))
        by_search = text(owner_client.get(url, {"q": "GAMMA"}))
        recent = text(
            owner_client.get(
                url, {"from": (timezone.now() - timedelta(days=7)).date().isoformat()}
            )
        )
        ancient = text(
            owner_client.get(
                url, {"to": (timezone.now() - timedelta(days=30)).date().isoformat()}
            )
        )

        assert "beta-paid.zip" in by_tier and "alpha-free.zip" not in by_tier
        assert "beta-paid.zip" in by_brand and "alpha-free.zip" not in by_brand
        assert "gamma-old.zip" in by_search and "alpha-free.zip" not in by_search
        assert "alpha-free.zip" in recent and "gamma-old.zip" not in recent
        assert "gamma-old.zip" in ancient and "alpha-free.zip" not in ancient

    def test_invalid_filter_values_are_ignored(self, owner, owner_client, make_served):
        """Invalid filter values are ignored."""
        make_served(owner, name="kept.zip")

        response = owner_client.get(
            reverse("library:my_files"),
            {
                "tier": "<script>",
                "from": "not-a-date",
                "to": "2026-99-99",
                "q": "x" * 500,
            },
        )

        assert response.status_code == 200
        assert "<script>" not in text(response).replace("<script src", "")

    def test_htmx_requests_get_only_the_results_fragment(
        self, owner, owner_client, make_served
    ):
        """HTMX requests get only the results fragment."""
        make_served(owner, name="fragment.zip")

        response = owner_client.get(reverse("library:my_files"), HTTP_HX_REQUEST="true")

        body = text(response)
        assert "fragment.zip" in body
        assert "<html" not in body
        assert "HX-Request" in response["Vary"]

    def test_pagination_preserves_filters_and_uses_htmx(
        self, owner, owner_client, make_served
    ):
        """Pagination preserves filters and uses HTMX."""
        for number in range(25):
            make_served(owner, name=f"bulk-{number:02d}.zip", tier="free")
        make_served(owner, name="paid-one.zip", tier="paid", price="5.00", charged=True)

        page = text(owner_client.get(reverse("library:my_files"), {"tier": "free"}))
        second = text(
            owner_client.get(reverse("library:my_files"), {"tier": "free", "page": 2})
        )

        assert "tier=free" in page and "page=2" in page
        assert 'hx-target="#library-results"' in page
        assert "paid-one.zip" not in page and "paid-one.zip" not in second
        shown_on_second = {
            f"bulk-{number:02d}.zip"
            for number in range(25)
            if f"bulk-{number:02d}.zip" in second
        }
        shown_on_first = {
            f"bulk-{number:02d}.zip"
            for number in range(25)
            if f"bulk-{number:02d}.zip" in page
        }
        assert len(shown_on_first) == 20
        assert len(shown_on_second) == 5
        assert not shown_on_first & shown_on_second
        assert "Page 2 of 2" in second

    def test_library_reads_the_single_served_record(
        self, owner, owner_client, make_served
    ):
        """Library reads the single served record."""
        make_served(owner, name="one.zip")
        assert ServedDownload.objects.filter(user=owner).count() == 1

        page = text(owner_client.get(reverse("library:my_files")))

        assert "one.zip" in page


class TestQuotaPanel:
    """Quota panel tests."""

    def test_library_shows_the_meter_with_accessible_text_and_reset(
        self, owner, owner_client, make_served
    ):
        """Library shows the meter with accessible text and reset."""
        firmware = make_served(owner)
        entitlements.consume_quota(owner, firmware, reason="free")

        page = text(owner_client.get(reverse("library:my_files")))

        assert "<meter" in page
        assert "1 of 5 used today" in page
        assert "4</strong> left of 5" in page
        assert "resets" in page
        assert "Free" in page
        assert reverse("shop:pricing") in page

    def test_quota_page_shows_the_allowance_and_fair_usage_and_counts_paid_files(
        self, owner, owner_client, make_user, make_served
    ):
        """Quota page shows the allowance and fair usage and counts paid files."""
        staff = make_user("quota_staff")
        paid = make_served(owner, tier="paid", price="4.00", charged=True)
        services.mark_order_paid(
            entitlements.request_purchase(owner, paid).pk, staff_user=staff
        )
        entitlements.consume_quota(owner, paid, reason="paid")

        page = text(owner_client.get(reverse("library:my_quota")))

        assert "New files today" in page
        assert "Fair use · files this month" in page
        assert "1 of 5 used today" in page
        assert "0 of 20 used this month" in page
        assert "5 files per day" in page

    def test_purchased_but_unserved_files_are_listed_as_available(
        self, owner, owner_client, make_user, make_device
    ):
        """Purchased but unserved files are listed as available."""
        staff = make_user("purchase_staff")
        brand, model, variant = make_device()
        firmware = OfficialFirmware.objects.create(
            original_file_name="waiting.zip",
            stored_file_path="/firmware/waiting.zip",
            brand=brand,
            model=model,
            variant=variant,
            is_verified=True,
            is_active=True,
            access_tier="paid",
            approved_price=Decimal("6.00"),
            file_size=FILE_SIZE,
        )
        services.mark_order_paid(
            entitlements.request_purchase(owner, firmware).pk, staff_user=staff
        )

        quota = text(owner_client.get(reverse("library:my_quota")))
        library = text(owner_client.get(reverse("library:my_files")))

        for page in (quota, library):
            assert "Purchased — download available" in page
            assert "waiting.zip" in page

    def test_unlimited_package_is_described_as_unlimited(self, owner, owner_client):
        """Unlimited package is described as unlimited."""
        tier = PackageTier.objects.create(
            name="Pro", slug="pro", price=Decimal(9), bandwidth_enabled=False
        )
        services.activate_package(owner, tier)

        page = text(owner_client.get(reverse("library:my_quota")))

        assert "Pro" in page
        assert "Unlimited" in page

    def test_quota_isolated_per_user(self, stranger, owner_client, make_served):
        """Quota isolated per user."""
        entitlements.consume_quota(stranger, make_served(stranger), reason="free")

        page = text(owner_client.get(reverse("library:my_quota")))

        assert "0 of 5 used today" in page

    def test_quota_page_without_the_shop_says_unavailable(self, owner_client):
        """Quota page without the shop says unavailable."""
        registry = AppRegistry.get_solo()
        registry.shop_enabled = False
        registry.save()

        response = owner_client.get(reverse("library:my_quota"))

        assert response.status_code == 200
        assert "Download quotas are not available" in text(response)
        assert "<meter" not in text(response)

    def test_without_the_firmware_app_the_library_and_uploads_are_empty(
        self, owner, owner_client, make_served
    ):
        """Without the firmware app the library and uploads are empty."""
        make_served(owner, name="hidden.zip")
        registry = AppRegistry.get_solo()
        registry.firmwares_enabled = False
        registry.save()

        library = text(owner_client.get(reverse("library:my_files")))
        uploads = text(owner_client.get(reverse("library:my_uploads")))

        assert "hidden.zip" not in library
        assert "Nothing in your library yet" in library
        assert "You have not contributed any firmware" in uploads
