"""Tests for driver source seeding."""

from __future__ import annotations

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.firmwares.driver_catalog import drivers_for_tool, models_for_driver
from apps.firmwares.models import (
    Brand,
    DeviceDriver,
    FlashingTool,
    FlashingToolCategory,
    Model,
)

pytestmark = pytest.mark.django_db


def test_driver_source_seed_is_scoped_idempotent_and_linkable(capsys):
    """Driver source seed is scoped idempotent and linkable."""
    samsung = Brand.objects.create(name="Samsung", slug="samsung")
    google = Brand.objects.create(name="Google", slug="google")
    model = Model.objects.create(
        brand=samsung,
        name="Galaxy Test",
        slug="galaxy-test",
    )

    call_command(
        "seed_driver_sources",
        "--confirm",
        "--brand",
        "samsung",
        "--brand",
        "google",
    )

    drivers = DeviceDriver.objects.order_by("slug")
    assert set(drivers.values_list("brand__slug", flat=True)) == {"google", "samsung"}
    samsung_driver = drivers.get(brand=samsung)
    google_driver = drivers.get(brand=google)
    assert (
        samsung_driver.source_url == "https://developer.samsung.com/android-usb-driver"
    )
    assert (
        google_driver.source_url == "https://developer.android.com/studio/run/win-usb"
    )
    assert samsung_driver.is_active and google_driver.is_active
    assert list(models_for_driver(samsung_driver)) == [model]
    assert FlashingTool.objects.count() == 0

    category = FlashingToolCategory.objects.create(
        name="OEM recovery",
        slug="oem-recovery",
    )
    tool = FlashingTool.objects.create(
        category=category,
        name="Samsung Recovery Utility",
        slug="samsung-recovery-utility",
        is_active=True,
    )
    tool.supported_brands.add(samsung)
    assert list(drivers_for_tool(tool)) == [samsung_driver]

    samsung_driver.description = "Staff-curated note."
    samsung_driver.save(update_fields=("description", "updated_at"))
    call_command(
        "seed_driver_sources",
        "--confirm",
        "--brand",
        "samsung",
        "--brand",
        "google",
    )
    samsung_driver.refresh_from_db()
    assert DeviceDriver.objects.count() == 2
    assert samsung_driver.description == "Staff-curated note."
    assert "0 created, 2 already present" in capsys.readouterr().out


def test_driver_source_seed_rejects_unsourced_service_tool_names():
    """Driver source seed rejects unsourced service tool names."""
    Brand.objects.create(name="Samsung", slug="samsung")

    with pytest.raises(CommandError, match="No curated OEM driver source"):
        call_command(
            "seed_driver_sources",
            "--confirm",
            "--brand",
            "cm2",
        )

    assert DeviceDriver.objects.count() == 0
