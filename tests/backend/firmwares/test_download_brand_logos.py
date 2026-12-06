"""Tests for download brand logos."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command

from apps.firmwares import conf
from apps.firmwares.management.commands import download_brand_logos
from apps.firmwares.models import Brand

pytestmark = pytest.mark.django_db


def test_dry_run_previews_changes_without_network_database_or_filesystem_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dry run previews changes without network database or filesystem writes."""
    existing = Brand.objects.create(
        name="Existing Brand",
        slug="existing-brand",
        website_url="",
        description="",
    )
    brands = [
        (
            "Existing Brand",
            "existing",
            "https://existing.example",
            False,
            "Existing description",
        ),
        ("New Brand", None, "https://new.example", True, "New description"),
    ]
    monkeypatch.setattr(download_brand_logos, "BRANDS", brands)
    monkeypatch.setattr(conf, "base_dir", lambda: tmp_path)
    monkeypatch.setattr(
        download_brand_logos,
        "_download_simple_icon",
        lambda _slug: pytest.fail("dry-run attempted a CDN request"),
    )
    output = StringIO()

    call_command("download_brand_logos", "--dry-run", stdout=output)

    existing.refresh_from_db()
    assert existing.website_url == ""
    assert existing.description == ""
    assert Brand.objects.count() == 1
    assert not Brand.objects.filter(slug="new-brand").exists()
    assert not (tmp_path / "static" / "img" / "brands").exists()
    assert "no network, database, or filesystem writes" in output.getvalue()
    assert "Would create: 1 brand record(s)" in output.getvalue()
    assert "Would update: 1 brand record(s)" in output.getvalue()
    assert "Would write: 2 logo file(s)" in output.getvalue()
    assert "Would attempt: 1 CDN request(s)" in output.getvalue()
    assert "Would generate: 1 placeholder(s)" in output.getvalue()
