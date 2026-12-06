"""Content-hashed public Vite assets resolved from the public build manifest."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from typing import Any, Final, cast

from django import template
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.templatetags.static import static
from django.utils.html import format_html_join
from django.utils.safestring import SafeString

register = template.Library()

PUBLIC_BUILD_PREFIX: Final = "build/"
_MANIFEST_RELATIVE: Final = Path("static") / "build" / ".vite" / "manifest.json"
_manifest_cache: dict[Path, tuple[int, dict[str, dict[str, Any]]]] = {}


class PublicAssetsError(ImproperlyConfigured):
    """The public build manifest is missing, malformed, or internally inconsistent."""


def _manifest_path() -> Path:
    override = getattr(settings, "PUBLIC_ASSET_MANIFEST", None)
    return Path(override) if override else Path(settings.BASE_DIR) / _MANIFEST_RELATIVE


def load_public_manifest() -> dict[str, dict[str, Any]]:
    """Return the public Vite manifest, re-reading it when the file changes."""
    path = _manifest_path()
    try:
        mtime = path.stat().st_mtime_ns
    except OSError as error:
        raise PublicAssetsError(
            f"Public asset manifest not found at {path}. Run `npm run build:public`."
        ) from error
    cached = _manifest_cache.get(path)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise PublicAssetsError(
            f"Public asset manifest {path} is unreadable: {error}"
        ) from error
    if not isinstance(parsed, dict) or any(
        not isinstance(item, dict) for item in parsed.values()
    ):
        raise PublicAssetsError(
            f"Public asset manifest {path} must map entries to objects."
        )
    if not any(item.get("isEntry") for item in parsed.values()):
        raise PublicAssetsError(f"Public asset manifest {path} has no entry chunks.")
    manifest = cast("dict[str, dict[str, Any]]", parsed)
    _manifest_cache[path] = (mtime, manifest)
    return manifest


def public_asset_url(entry: str) -> str:
    """Resolve a Vite manifest key to its static URL."""
    manifest = load_public_manifest()
    chunk = manifest.get(entry)
    if chunk is None:
        raise PublicAssetsError(f"Public asset manifest has no entry {entry!r}.")
    filename = chunk.get("file")
    if not isinstance(filename, str) or not filename:
        raise PublicAssetsError(
            f"Public asset manifest entry {entry!r} has no output file."
        )
    return _static_url(filename, entry)


def _static_url(filename: str, entry: str) -> str:
    """Reject manifest paths that could escape the public build directory."""
    path = PurePosixPath(filename)
    if path.is_absolute() or ".." in path.parts or "\\" in filename:
        raise PublicAssetsError(
            f"Public asset manifest entry {entry!r} has an unsafe output path."
        )
    return static(f"{PUBLIC_BUILD_PREFIX}{filename}")


def _chunk_css(
    manifest: dict[str, dict[str, Any]], key: str, seen: set[str]
) -> Iterable[str]:
    """Yield the CSS files of a chunk and all its static imports."""
    if key in seen:
        return
    seen.add(key)
    chunk = manifest.get(key)
    if chunk is None:
        raise PublicAssetsError(
            f"Public asset manifest references unknown chunk {key!r}."
        )
    imports = chunk.get("imports", [])
    if not isinstance(imports, list) or any(
        not isinstance(imported, str) for imported in imports
    ):
        raise PublicAssetsError(
            f"Public asset manifest entry {key!r} has invalid imports."
        )
    for imported in imports:
        yield from _chunk_css(manifest, imported, seen)
    filename = chunk.get("file")
    if isinstance(filename, str) and filename.endswith(".css"):
        yield filename
    css = chunk.get("css", [])
    if not isinstance(css, list) or any(not isinstance(name, str) for name in css):
        raise PublicAssetsError(
            f"Public asset manifest entry {key!r} has invalid stylesheets."
        )
    yield from css


def public_asset_styles(entry: str) -> list[str]:
    """Return the stylesheet URLs for an entry and its imported chunks."""
    manifest = load_public_manifest()
    if entry not in manifest:
        raise PublicAssetsError(f"Public asset manifest has no entry {entry!r}.")
    styles = list(dict.fromkeys(_chunk_css(manifest, entry, set())))
    return [_static_url(filename, entry) for filename in styles]


@register.simple_tag
def public_asset(entry: str) -> str:
    """Resolve one hashed public asset URL for templates."""
    return public_asset_url(entry)


@register.simple_tag
def public_asset_stylesheets(entry: str) -> SafeString:
    """Render hashed stylesheets imported by one public entry."""
    urls = public_asset_styles(entry)
    return format_html_join(
        "\n",
        '<link rel="stylesheet" href="{}">',
        ((url,) for url in urls),
    )
