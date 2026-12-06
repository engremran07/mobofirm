from __future__ import annotations

import ipaddress
import secrets

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Q

from apps.core.seeding import require_local_database
from apps.firmwares.models import (
    EngineeringFirmware,
    ModifiedFirmware,
    OfficialFirmware,
    OtherFirmware,
    ReadbackFirmware,
)
from apps.firmwares.seeding import LOCAL_TEST_SIZE_MIB, MIB
from apps.firmwares.signal_handlers import batched_blog_sync

MIN_SIZE_MIB, MAX_SIZE_MIB = LOCAL_TEST_SIZE_MIB
FIRMWARE_MODELS = (
    OfficialFirmware,
    EngineeringFirmware,
    ReadbackFirmware,
    ModifiedFirmware,
    OtherFirmware,
)


def _verify_connected_database() -> None:
    if connection.vendor == "sqlite":
        return
    if connection.vendor != "postgresql":
        raise CommandError(
            "Refusing to seed firmware sizes on an unsupported database."
        )

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_database(), inet_server_addr()::text, inet_server_port()"
        )
        database_name, server_address, server_port = cursor.fetchone()

    if database_name != connection.settings_dict.get("NAME"):
        raise CommandError("Refusing to seed firmware sizes: database name mismatch.")
    try:
        is_loopback = (
            ipaddress.ip_interface(server_address).ip.is_loopback
            if server_address
            else False
        )
        configured_port = int(connection.settings_dict.get("PORT") or 5432)
    except (TypeError, ValueError) as error:
        raise CommandError(
            "Refusing to seed firmware sizes: invalid PostgreSQL target details."
        ) from error
    if not is_loopback or server_port != configured_port:
        raise CommandError(
            "Refusing to seed firmware sizes: connected PostgreSQL server "
            "is not the configured loopback target."
        )


class Command(BaseCommand):
    help = (
        "Fill missing or zero sizes on active, verified firmware records with "
        "random local-test values between 64 and 4096 MiB."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--confirm",
            action="store_true",
            help="Required: acknowledge that local firmware records will be updated.",
        )

    def handle(self, *args, **options):
        require_local_database(confirm=options["confirm"])
        _verify_connected_database()

        missing_size = Q(file_size__isnull=True) | Q(file_size__lte=0)
        updated_by_model: dict[str, int] = {}
        with transaction.atomic(), batched_blog_sync():
            for model in FIRMWARE_MODELS:
                queryset = (
                    model.objects.select_for_update()
                    .filter(is_active=True, is_verified=True)
                    .filter(missing_size)
                    .order_by("pk")
                )
                updated = 0
                for firmware in queryset.iterator(chunk_size=200):
                    size_mib = MIN_SIZE_MIB + secrets.randbelow(
                        MAX_SIZE_MIB - MIN_SIZE_MIB + 1
                    )
                    firmware.file_size = size_mib * MIB
                    firmware.save(update_fields=("file_size",))
                    updated += 1
                updated_by_model[model.__name__] = updated

        total_updated = sum(updated_by_model.values())
        self.stdout.write("Firmware sizes updated for local testing (64-4096 MiB):")
        for model_name, count in updated_by_model.items():
            self.stdout.write(f"  {model_name}: {count}")
        self.stdout.write(f"Total updated: {total_updated}")
