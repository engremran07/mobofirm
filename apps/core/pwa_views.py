"""HTTP endpoints for the public progressive web app."""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from .pwa import (
    MANIFEST_CONTENT_TYPE,
    build_manifest,
    head_links,
    pwa_enabled,
    render_worker,
)


@require_GET
def manifest(request: HttpRequest) -> HttpResponse:
    if not pwa_enabled():
        return HttpResponse(status=404, headers={"Cache-Control": "no-store"})
    response = JsonResponse(build_manifest())
    response["Content-Type"] = MANIFEST_CONTENT_TYPE
    response["Cache-Control"] = "no-cache"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_GET
def offline(request: HttpRequest) -> HttpResponse:
    links = head_links()
    if links is None:
        return HttpResponse(status=404, headers={"Cache-Control": "no-store"})
    response = render(request, "pwa/offline.html", {"theme_color": links.theme_color})
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_GET
def worker(_request: HttpRequest) -> HttpResponse:
    script, version = render_worker()
    response = HttpResponse(
        script, content_type="application/javascript; charset=utf-8"
    )
    response["Cache-Control"] = "no-cache"
    response["Service-Worker-Allowed"] = "/"
    response["X-Content-Type-Options"] = "nosniff"
    response["X-PWA-Worker-Version"] = version
    return response
