"""Tests for tracking privacy migration."""

from __future__ import annotations

from datetime import timedelta
from importlib import import_module
from typing import ClassVar
from unittest.mock import patch
from uuid import uuid4

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import FieldDoesNotExist
from django.db import connection, migrations
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

from apps.firmwares.tracking_privacy import daily_identifier_hash


class FirmwareTrackingPrivacyMigrationTests(TransactionTestCase):
    """Firmware tracking privacy migration tests."""

    migrate_from: ClassVar[tuple[tuple[str, str], ...]] = (
        ("firmwares", "0019_alter_model_brand"),
    )
    migrate_to: ClassVar[tuple[tuple[str, str], ...]] = (
        ("firmwares", "0020_anonymize_tracking_identifiers"),
    )

    def migrate(self, target):
        """Migrate."""
        executor = MigrationExecutor(connection)
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def tearDown(self):
        self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
        super().tearDown()

    def test_existing_identifiers_are_hashed_before_raw_fields_are_removed(self):
        """Existing identifiers are hashed before raw fields are removed."""
        migration_module = import_module(
            "apps.firmwares.migrations.0020_anonymize_tracking_identifiers"
        )
        data_migration = next(
            operation
            for operation in migration_module.Migration.operations
            if isinstance(operation, migrations.RunPython)
        )
        self.assertFalse(data_migration.reversible)
        with patch.object(data_migration, "reverse_code", migrations.RunPython.noop):
            old_apps = self.migrate(self.migrate_from)

        FirmwareView = old_apps.get_model("firmwares", "FirmwareView")
        FirmwareDownloadAttempt = old_apps.get_model(
            "firmwares", "FirmwareDownloadAttempt"
        )
        content_type, _ = ContentType.objects.get_or_create(
            app_label="firmwares", model="officialfirmware"
        )
        viewed_at = timezone.now() - timedelta(days=2)
        view = FirmwareView.objects.create(
            content_type_id=content_type.pk,
            object_id=uuid4(),
            session_key="privacy-migration-test",
            ip_address="203.0.113.44",
            user_agent="Legacy test agent",
        )
        FirmwareView.objects.filter(pk=view.pk).update(viewed_at=viewed_at)
        attempt = FirmwareDownloadAttempt.objects.create(
            content_type_id=content_type.pk,
            object_id=uuid4(),
            ip_address="203.0.113.45",
        )
        initiated_at = viewed_at - timedelta(hours=1)
        FirmwareDownloadAttempt.objects.filter(pk=attempt.pk).update(
            initiated_at=initiated_at
        )

        new_apps = self.migrate(self.migrate_to)
        NewFirmwareView = new_apps.get_model("firmwares", "FirmwareView")
        NewFirmwareDownloadAttempt = new_apps.get_model(
            "firmwares", "FirmwareDownloadAttempt"
        )
        migrated_view = NewFirmwareView.objects.get(pk=view.pk)
        migrated_attempt = NewFirmwareDownloadAttempt.objects.get(pk=attempt.pk)

        self.assertEqual(
            migrated_view.ip_hash,
            daily_identifier_hash(
                "203.0.113.44", kind="ip", day=timezone.localdate(viewed_at)
            ),
        )
        self.assertEqual(
            migrated_view.user_agent_hash,
            daily_identifier_hash(
                "Legacy test agent",
                kind="user_agent",
                day=timezone.localdate(viewed_at),
            ),
        )
        self.assertEqual(
            migrated_attempt.ip_hash,
            daily_identifier_hash(
                "203.0.113.45",
                kind="ip",
                day=timezone.localdate(initiated_at),
            ),
        )
        with self.assertRaises(FieldDoesNotExist):
            NewFirmwareView._meta.get_field("ip_address")
        with self.assertRaises(FieldDoesNotExist):
            NewFirmwareView._meta.get_field("user_agent")
        with self.assertRaises(FieldDoesNotExist):
            NewFirmwareDownloadAttempt._meta.get_field("ip_address")
