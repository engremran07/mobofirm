"""Content-hashed public asset manifest resolution."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from django.template import Context, Template

from apps.core.templatetags.public_assets import (
    PublicAssetsError,
    load_public_manifest,
    public_asset_styles,
    public_asset_url,
)
from scripts.check_offline_assets import check_build

PUBLIC_MANIFEST: dict[str, dict[str, Any]] = {
    "frontend/src/styles/tokens.scss": {
        "file": "assets/tokens-AAA.css",
        "isEntry": True,
    },
    "frontend/src/theme-init.js": {
        "file": "assets/theme-init-BBB.js",
        "isEntry": True,
    },
    "frontend/src/site.js": {
        "file": "assets/site-CCC.js",
        "isEntry": True,
        "imports": ["_shared-DDD.js"],
        "css": ["assets/site-EEE.css"],
    },
    "_shared-DDD.js": {
        "file": "assets/chunks/shared-DDD.js",
        "css": ["assets/shared-FFF.css"],
    },
    "frontend/src/editor.js": {
        "file": "assets/editor-GGG.js",
        "isEntry": True,
    },
}


def _write_manifest(path: Path, manifest: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_public_asset_tags_resolve_js_and_imported_css(
    settings: Any, tmp_path: Path
) -> None:
    """Public URLs come from the manifest, including styles of imported chunks."""
    settings.PUBLIC_ASSET_MANIFEST = str(
        _write_manifest(tmp_path / "manifest.json", PUBLIC_MANIFEST)
    )
    template = Template(
        "{% load public_assets %}"
        "{% public_asset 'frontend/src/site.js' %}"
        "{% public_asset_stylesheets 'frontend/src/site.js' %}"
    )

    html = template.render(Context({}))

    assert "/static/build/assets/site-CCC.js" in html
    assert "/static/build/assets/site-EEE.css" in html
    assert "/static/build/assets/shared-FFF.css" in html
    assert html.index("shared-FFF.css") < html.index("site-EEE.css")


def test_public_asset_resolver_fails_loudly_for_missing_manifest_or_entry(
    settings: Any, tmp_path: Path
) -> None:
    """Public asset resolver fails loudly for missing manifest or entry."""
    settings.PUBLIC_ASSET_MANIFEST = str(tmp_path / "absent.json")
    with pytest.raises(PublicAssetsError, match="npm run build:public"):
        load_public_manifest()

    settings.PUBLIC_ASSET_MANIFEST = str(
        _write_manifest(tmp_path / "manifest.json", PUBLIC_MANIFEST)
    )
    with pytest.raises(PublicAssetsError, match="no entry"):
        public_asset_url("frontend/src/missing.js")


def test_public_asset_styles_rejects_missing_imports(
    settings: Any, tmp_path: Path
) -> None:
    """Public asset styles rejects missing imports."""
    manifest = {
        "frontend/src/site.js": {
            "file": "assets/site.js",
            "isEntry": True,
            "imports": ["_missing.js"],
        }
    }
    settings.PUBLIC_ASSET_MANIFEST = str(
        _write_manifest(tmp_path / "manifest.json", manifest)
    )

    with pytest.raises(PublicAssetsError, match="unknown chunk"):
        public_asset_styles("frontend/src/site.js")


def test_offline_check_requires_and_validates_public_manifest(tmp_path: Path) -> None:
    """Offline check requires and validates public manifest."""
    with_missing_manifest = check_build(
        tmp_path,
        manifest_required=True,
        build_command="npm run build:public",
    )
    assert len(with_missing_manifest) == 1
    assert "npm run build:public" in with_missing_manifest[0]

    outputs = {
        filename
        for entry in PUBLIC_MANIFEST.values()
        for filename in [entry["file"], *entry.get("css", [])]
    }
    for filename in outputs:
        output = tmp_path / filename
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("", encoding="utf-8")
    _write_manifest(tmp_path / ".vite" / "manifest.json", PUBLIC_MANIFEST)
    assert (
        check_build(
            tmp_path,
            manifest_required=True,
            build_command="npm run build:public",
        )
        == []
    )

    (tmp_path / "assets" / "site-CCC.js").unlink()
    missing_output = check_build(
        tmp_path,
        manifest_required=True,
        build_command="npm run build:public",
    )
    assert any("references missing file" in problem for problem in missing_output)
