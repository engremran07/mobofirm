"""Tests for PWA."""

from __future__ import annotations

import json

import pytest
from django.test import Client, override_settings
from django.urls import reverse

pytestmark = pytest.mark.django_db


@override_settings(PWA_ENABLED=True)
def test_manifest_and_offline_fallback_are_public_and_cache_policy_is_explicit() -> (
    None
):
    """Manifest and offline fallback are public and cache policy is explicit."""
    client = Client()

    manifest_response = client.get(reverse("pwa_manifest"))
    manifest = json.loads(manifest_response.content)
    assert manifest_response.status_code == 200
    assert manifest_response["Content-Type"].startswith("application/manifest+json")
    assert manifest_response["Cache-Control"] == "no-cache"
    assert manifest["scope"] == manifest["start_url"] == "/"
    assert len(manifest["icons"]) == 3
    assert {icon["sizes"] for icon in manifest["icons"]} == {
        "192x192",
        "512x512",
    }
    assert {icon["purpose"] for icon in manifest["icons"]} == {"any", "maskable"}

    offline_response = client.get(reverse("pwa_offline"))
    assert offline_response.status_code == 200
    assert offline_response["Cache-Control"] == "no-store"
    normalized_html = b" ".join(offline_response.content.split())
    assert b"private pages and downloads are never available offline" in normalized_html
    expected_theme_color = (
        f'<meta name="theme-color" content="{manifest["theme_color"]}">'.encode()
    )
    assert expected_theme_color in normalized_html


@override_settings(PWA_ENABLED=True)
def test_worker_is_root_scoped_and_limits_storage_to_static_assets() -> None:
    """Worker is root scoped and limits storage to static assets."""
    response = Client().get(reverse("pwa_worker"))
    script = response.content.decode()
    config_json = script.partition("self.MF_PWA = ")[2].partition(";\n")[0]
    config = json.loads(config_json)
    icon_urls = {
        "/static/core/pwa/icon-192.png",
        "/static/core/pwa/icon-512.png",
        "/static/core/pwa/icon-maskable-512.png",
    }

    assert response.status_code == 200
    assert response["Service-Worker-Allowed"] == "/"
    assert response["Cache-Control"] == "no-cache"
    assert "/static/build/" in script
    assert "/static/core/pwa/" in script
    assert '"neverHandle"' in script
    assert '"/d/"' in script
    assert 'request.mode === "navigate"' in script
    assert "cache.addAll" in script
    assert "cache.put" not in script
    assert icon_urls.issubset(config["precache"])
    assert any(path.startswith("/static/build/assets/") for path in config["precache"])


@override_settings(PWA_ENABLED=False)
def test_kill_switch_hides_app_resources_and_removes_only_owned_caches() -> None:
    """Kill switch hides app resources and removes only owned caches."""
    client = Client()

    assert client.get(reverse("pwa_manifest")).status_code == 404
    assert client.get(reverse("pwa_offline")).status_code == 404

    response = client.get(reverse("pwa_worker"))
    script = response.content.decode()
    assert response.status_code == 200
    assert response["Service-Worker-Allowed"] == "/"
    assert "self.registration.unregister()" in script
    assert 'name.startsWith("mobofirm-static-")' in script


@override_settings(PWA_ENABLED=False)
def test_disabled_public_shell_still_advertises_kill_switch_worker() -> None:
    """Disabled public shell still advertises kill switch worker."""
    response = Client().get(reverse("home"))
    content = response.content

    assert response.status_code == 200
    assert b'<meta name="pwa-worker" content="/sw.js">' in content
    assert b'<link rel="manifest"' not in content
