"""Seed sourced OEM driver metadata without seeding other catalogue records."""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.core.seeding import require_local_database
from apps.firmwares.models import Brand
from apps.firmwares.seed_data import OEM_USB_DRIVER_SEEDS
from apps.firmwares.seeding import seed_driver_sources


class Command(BaseCommand):
    help = (
        "Create missing OEM driver-source records from the curated official-source "
        "catalogue. Additive and idempotent; does not create tools or firmware."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--confirm",
            action="store_true",
            help="Required: acknowledge that records are written to this database.",
        )
        parser.add_argument(
            "--brand",
            action="append",
            dest="brands",
            help="Seed only this existing OEM brand slug; may be supplied more than once.",
        )

    def handle(self, *args, **options):
        require_local_database(confirm=options["confirm"])
        brand_slugs = set(options["brands"] or [])
        if brand_slugs:
            sourced_brands = {
                slug for seed in OEM_USB_DRIVER_SEEDS for slug in seed.brands
            }
            unsupported = brand_slugs - sourced_brands
            if unsupported:
                raise CommandError(
                    "No curated OEM driver source exists for: "
                    + ", ".join(sorted(unsupported))
                )
            existing_brands = set(
                Brand.objects.filter(slug__in=brand_slugs).values_list(
                    "slug", flat=True
                )
            )
            missing = brand_slugs - existing_brands
            if missing:
                raise CommandError(
                    "Brand records must exist before seeding driver sources: "
                    + ", ".join(sorted(missing))
                )
        report = seed_driver_sources(brand_slugs=brand_slugs or None)
        self.stdout.write("== OEM driver sources")
        for line in report.lines():
            self.stdout.write(line)
