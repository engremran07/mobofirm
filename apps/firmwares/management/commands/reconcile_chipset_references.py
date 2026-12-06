"""Reconcile in-scope raw chipset references on existing catalog records."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.core.seeding import require_local_database
from apps.firmwares.chipset_reconciliation import reconcile_chipset_references


class Command(BaseCommand):
    help = (
        "Link recognized phone/tablet chipset text to canonical chipset records. "
        "Unrecognized and known non-phone/tablet records remain unchanged."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--confirm",
            action="store_true",
            help="Required: acknowledge the local catalog reconciliation.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report planned links without writing catalog records.",
        )

    def handle(self, *args, **options):
        require_local_database(confirm=options["confirm"])
        report = reconcile_chipset_references(dry_run=options["dry_run"])
        action = "Planned" if report.dry_run else "Completed"
        self.stdout.write(f"== {action} chipset-reference reconciliation")
        self.stdout.write(f"  Models linked: {report.models_linked}")
        self.stdout.write(f"  Variants linked: {report.variants_linked}")
        self.stdout.write(f"  Chipsets created: {report.chipsets_created}")
        self.stdout.write(f"  Vendors created: {report.vendors_created}")
        self.stdout.write(
            f"  Out-of-scope rows left unchanged: {report.out_of_scope_rows}"
        )
        self.stdout.write(
            f"  Unsupported rows left unchanged: {report.unsupported_rows}"
        )
        if report.recognized_chipsets:
            self.stdout.write("  Recognized chipset links:")
            for value, count in sorted(report.recognized_chipsets.items()):
                self.stdout.write(f"    {count} x {value}")
        for heading, values in (
            ("Out-of-scope records", report.out_of_scope_values),
            ("Unsupported chipset text", report.unsupported_values),
        ):
            if values:
                self.stdout.write(f"  {heading}:")
                for value, count in sorted(values.items()):
                    self.stdout.write(f"    {count} x {value}")
