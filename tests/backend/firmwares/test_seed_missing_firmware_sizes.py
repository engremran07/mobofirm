"""Tests for seed missing firmware sizes."""

from __future__ import annotations

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.firmwares.management.commands import seed_missing_firmware_sizes
from apps.firmwares.models import (
    EngineeringFirmware,
    ModifiedFirmware,
    OfficialFirmware,
    OtherFirmware,
    ReadbackFirmware,
)

pytestmark = pytest.mark.django_db


def _firmware(model, name, **values):
    return model.objects.create(
        original_file_name=name,
        stored_file_path=f"/test/{name}",
        **values,
    )


def test_command_updates_only_missing_sizes_on_available_firmware(capsys):
    """Command updates only missing sizes on available firmware."""
    models = (
        OfficialFirmware,
        EngineeringFirmware,
        ReadbackFirmware,
        ModifiedFirmware,
        OtherFirmware,
    )
    updated = [
        _firmware(model, f"{model.__name__}.zip", is_verified=True) for model in models
    ]
    zero_sized = _firmware(OfficialFirmware, "zero.zip", is_verified=True, file_size=0)
    existing = _firmware(
        OfficialFirmware, "existing.zip", is_verified=True, file_size=123456
    )
    inactive = _firmware(
        OfficialFirmware, "inactive.zip", is_verified=True, is_active=False
    )
    unverified = _firmware(OfficialFirmware, "unverified.zip", is_verified=False)

    call_command("seed_missing_firmware_sizes", "--confirm")

    for firmware in [*updated, zero_sized]:
        firmware.refresh_from_db()
        assert 64 * 1024 * 1024 <= firmware.file_size <= 4096 * 1024 * 1024
        assert firmware.file_size % (1024 * 1024) == 0
    existing.refresh_from_db()
    inactive.refresh_from_db()
    unverified.refresh_from_db()
    assert existing.file_size == 123456
    assert inactive.file_size is None
    assert unverified.file_size is None
    assert "Total updated: 6" in capsys.readouterr().out

    call_command("seed_missing_firmware_sizes", "--confirm")
    assert "Total updated: 0" in capsys.readouterr().out


def test_command_requires_confirmation_before_writing():
    """Command requires confirmation before writing."""
    firmware = _firmware(OfficialFirmware, "missing.zip", is_verified=True)

    with pytest.raises(CommandError, match="--confirm"):
        call_command("seed_missing_firmware_sizes")

    firmware.refresh_from_db()
    assert firmware.file_size is None


class _FakeCursor:
    def __init__(self, row):
        self.row = row

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, query):
        """Return execute."""
        assert "inet_server_addr" in query

    def fetchone(self):
        """Return fetchone."""
        return self.row


class _FakePostgresConnection:
    vendor = "postgresql"

    def __init__(self, row):
        self.row = row
        self.settings_dict = {"NAME": "mobofirm", "PORT": "5432"}

    def cursor(self):
        """Return cursor."""
        return _FakeCursor(self.row)


@pytest.mark.parametrize(
    ("address", "should_raise"),
    [("127.0.0.1/32", False), ("::1/128", False), ("192.0.2.1/32", True)],
)
def test_postgres_target_check_parses_cidr_addresses(
    monkeypatch, address, should_raise
):
    """Postgres target check parses cidr addresses."""
    monkeypatch.setattr(
        seed_missing_firmware_sizes,
        "connection",
        _FakePostgresConnection(("mobofirm", address, 5432)),
    )

    if should_raise:
        with pytest.raises(CommandError, match="loopback target"):
            seed_missing_firmware_sizes._verify_connected_database()
    else:
        seed_missing_firmware_sizes._verify_connected_database()
