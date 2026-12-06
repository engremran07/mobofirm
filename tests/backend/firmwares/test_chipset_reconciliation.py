"""Tests for chipset reconciliation."""

from __future__ import annotations

from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.firmwares.chipset_reconciliation import (
    ChipsetReferenceConflict,
    reconcile_chipset_references,
)
from apps.firmwares.models import Brand, Chipset, ChipsetVendor, Model, Variant

pytestmark = pytest.mark.django_db


def raw_model(brand: Brand, *, slug: str, chipset: str) -> Model:
    """Return raw model."""
    model = Model.objects.create(brand=brand, name=slug, slug=slug)
    Model.objects.filter(pk=model.pk).update(chipset=chipset, chipset_ref=None)
    model.refresh_from_db()
    return model


def raw_variant(model: Model, *, slug: str, chipset: str) -> Variant:
    """Return raw variant."""
    variant = Variant.objects.create(model=model, name=slug, slug=slug)
    Variant.objects.filter(pk=variant.pk).update(chipset=chipset, chipset_ref=None)
    variant.refresh_from_db()
    return variant


def get_brand(slug: str) -> Brand:
    """Get brand."""
    return Brand.objects.get_or_create(
        slug=slug, defaults={"name": slug.replace("-", " ").title()}
    )[0]


def test_dry_run_and_reconciliation_link_only_supported_phone_tablet_records():
    """Dry run and reconciliation link only supported phone tablet records."""
    intel = raw_model(get_brand("intel-oem"), slug="tablet", chipset="Intel Z2560")
    qti = raw_variant(intel, slug="et401", chipset="QTI QCS6690")
    excluded = (
        raw_model(get_brand("ubiquiti"), slug="uvp", chipset="Broadcom BCM11130"),
        raw_model(get_brand("google"), slug="emulator", chipset="Intel Z8000"),
        raw_model(get_brand("sony"), slug="nw-zx2", chipset="TI OMAP4430"),
        raw_model(get_brand("honeywell"), slug="ck75", chipset="TI OMAP4470"),
        raw_model(get_brand("zebra"), slug="tc501", chipset="QTI QCS6690"),
        raw_model(get_brand("razer"), slug="razer-edge", chipset="QTI SG8175P"),
        raw_model(get_brand("razer"), slug="razer-edge-5g", chipset="QTI SG8175P"),
        raw_model(get_brand("nvidia"), slug="shield", chipset="NVIDIA Tegra 4"),
        raw_model(
            get_brand("asus"),
            slug="transformer-aio-p1801",
            chipset="NVIDIA Tegra 3 T33",
        ),
        raw_model(get_brand("hp"), slug="slate21", chipset="NVIDIA Tegra 4 T40"),
        raw_model(get_brand("audi-ag"), slug="sdis1", chipset="NVIDIA Tegra 4 T40"),
        raw_model(get_brand("porsche"), slug="sdis1", chipset="NVIDIA Tegra 4 T40"),
        raw_model(get_brand("honda"), slug="a-da", chipset="NVIDIA Tegra 3 T30"),
        raw_model(
            get_brand("hp"),
            slug="hp-engage-one-essential-all-in-one-system",
            chipset="Intel C3230RK",
        ),
    )
    excluded_variant = raw_variant(
        excluded[0], slug="uvp-variant", chipset="Broadcom BCM11130"
    )
    unsupported = raw_model(
        get_brand("tv-maker"), slug="television", chipset="Amlogic S905X"
    )

    preview = reconcile_chipset_references(dry_run=True)

    assert (preview.models_linked, preview.variants_linked) == (1, 1)
    assert preview.chipsets_created == 2
    assert preview.vendors_created == 2
    assert preview.out_of_scope_rows == len(excluded) + 1
    assert preview.unsupported_rows == 1
    assert Chipset.objects.count() == 0
    assert ChipsetVendor.objects.count() == 0
    assert intel.chipset_ref_id is None and qti.chipset_ref_id is None

    result = reconcile_chipset_references()

    assert (result.models_linked, result.variants_linked) == (1, 1)
    assert (result.chipsets_created, result.vendors_created) == (2, 2)
    intel.refresh_from_db()
    qti.refresh_from_db()
    assert intel.chipset_ref is not None
    assert qti.chipset_ref is not None
    assert intel.chipset_ref.display_name == "Intel Atom Z2560"
    assert qti.chipset_ref.display_name == "Qualcomm QCS6690"
    assert all(model.chipset_ref_id is None for model in excluded)
    excluded_variant.refresh_from_db()
    assert excluded_variant.chipset_ref_id is None
    unsupported.refresh_from_db()
    assert unsupported.chipset_ref_id is None

    repeated = reconcile_chipset_references()
    assert (repeated.models_linked, repeated.variants_linked) == (0, 0)
    assert (repeated.chipsets_created, repeated.vendors_created) == (0, 0)
    assert Chipset.objects.count() == 2
    assert ChipsetVendor.objects.count() == 2


def test_conflicting_existing_chipset_slug_aborts_without_linking_records():
    """Conflicting existing chipset slug aborts without linking records."""
    chipset = raw_model(get_brand("asus"), slug="fonepad", chipset="Intel Atom Z2560")
    wrong_vendor = ChipsetVendor.objects.create(name="Other", slug="other")
    Chipset.objects.create(
        vendor=wrong_vendor,
        name="Wrong part",
        slug="intel-atom-z2560",
    )

    with pytest.raises(ChipsetReferenceConflict, match="expected 'Intel Atom Z2560'"):
        reconcile_chipset_references()

    chipset.refresh_from_db()
    assert chipset.chipset_ref_id is None


def test_management_command_requires_confirmation_and_previews_without_writing():
    """Management command requires confirmation and previews without writing."""
    model = raw_model(get_brand("asus"), slug="fonepad", chipset="Intel Atom Z2560")

    with pytest.raises(CommandError, match="--confirm"):
        call_command("reconcile_chipset_references")

    output = StringIO()
    call_command(
        "reconcile_chipset_references",
        "--confirm",
        "--dry-run",
        stdout=output,
    )

    assert "Planned chipset-reference reconciliation" in output.getvalue()
    model.refresh_from_db()
    assert model.chipset_ref_id is None
    assert Chipset.objects.count() == 0
    assert ChipsetVendor.objects.count() == 0
