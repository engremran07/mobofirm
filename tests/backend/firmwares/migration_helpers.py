"""Migration helpers helpers for the test suite."""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module
from unittest.mock import patch

from django.apps.registry import Apps
from django.db import migrations


def migrate_firmware_to_pre_privacy_state(migrate: Callable[[], Apps]) -> Apps:
    """Bypass identifier restoration while rebuilding disposable historical state."""
    migration_module = import_module(
        "apps.firmwares.migrations.0020_anonymize_tracking_identifiers"
    )
    data_migration = next(
        operation
        for operation in migration_module.Migration.operations
        if isinstance(operation, migrations.RunPython)
    )
    with patch.object(data_migration, "reverse_code", migrations.RunPython.noop):
        return migrate()
