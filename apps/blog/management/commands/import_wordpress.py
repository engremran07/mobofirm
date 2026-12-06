"""Import WordPress WXR content into Mobofirm."""

from __future__ import annotations

import html
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.blog.models import Category, Post, PostStatus
from apps.tags.models import Tag


class Command(BaseCommand):
    """Import posts, categories, and tags from a WordPress WXR export."""

    help = "Import basic posts/categories/tags from a WordPress WXR (XML) export."

    def add_arguments(self, parser):
        parser.add_argument("wxr_path", help="Path to WordPress XML export")
        parser.add_argument(
            "--author-email", help="Email of author to assign", default=None
        )
        parser.add_argument(
            "--status", help="Default status for imported posts", default="published"
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Count eligible posts without writing imported content.",
        )

    def handle(self, *args, **options):
        path = options["wxr_path"]
        author_email = options.get("author_email")
        default_status = options.get("status", "published").lower()
        try:
            tree = ET.parse(path)
        except (DefusedXmlException, ET.ParseError, OSError) as exc:
            raise CommandError(f"Failed to parse XML: {exc}") from exc

        root = tree.getroot()
        if root is None:
            raise CommandError("Invalid WXR: missing root element")
        channel = root.find("channel")
        if channel is None:
            raise CommandError("Invalid WXR: missing channel")

        ns = {
            "content": "http://purl.org/rss/1.0/modules/content/",
            "dc": "http://purl.org/dc/elements/1.1/",
            "wp": "http://wordpress.org/export/1.2/",
        }
        if options["dry_run"]:
            count = sum(
                item.findtext("wp:post_type", namespaces=ns) == "post"
                for item in channel.findall("item")
            )
            self.stdout.write(
                f"Dry-run: would import {count} posts from {path}. "
                "No database changes made."
            )
            return

        if not author_email:
            raise CommandError("An author email is required for a non-dry-run import.")
        user_model = get_user_model()
        author = user_model.objects.filter(email__iexact=author_email).first()
        if author is None:
            raise CommandError("No user matches the supplied author email.")

        imported = self._import_posts(
            channel.findall("item"), ns, default_status, author
        )

        self.stdout.write(self.style.SUCCESS(f"Imported {imported} posts from {path}"))

    def _import_posts(
        self,
        items: Iterable[Any],
        namespaces: dict[str, str],
        default_status: str,
        author: Any,
    ) -> int:
        """Import post items and return the number processed."""
        imported = 0
        for item in items:
            post_type = item.findtext("wp:post_type", namespaces=namespaces)
            if post_type != "post":
                continue
            self._import_post_item(item, namespaces, default_status, author)
            imported += 1
        return imported

    def _import_post_item(
        self,
        item: Any,
        namespaces: dict[str, str],
        default_status: str,
        author: Any,
    ) -> None:
        """Create or update one post from a WordPress item."""
        title = item.findtext("title") or "Untitled"
        body = item.findtext("content:encoded", namespaces=namespaces) or ""
        post_date = item.findtext("wp:post_date", namespaces=namespaces) or ""
        status = item.findtext("wp:status", namespaces=namespaces) or default_status

        publish_at = timezone.now()
        try:
            publish_at = datetime.fromisoformat(post_date)
        except ValueError:
            pass

        post, _created = Post.objects.get_or_create(
            title=html.unescape(title),
            defaults={
                "author": author,
                "body": body,
                "summary": (body[:240] if body else "") or title,
                "status": PostStatus.PUBLISHED if status == "publish" else status,
                "publish_at": publish_at,
                "published_at": publish_at,
            },
        )
        if author:
            post.author = author
        post.save()
        self._import_categories_and_tags(post, item)

    @staticmethod
    def _import_categories_and_tags(post: Post, item: Any) -> None:
        """Import the category and tags associated with a post item."""
        categories = [
            category.text
            for category in item.findall("category")
            if category.get("domain") == "category"
        ]
        tags = [
            tag.text
            for tag in item.findall("category")
            if tag.get("domain") == "post_tag"
        ]

        for category_name in categories:
            if not category_name:
                continue
            category, _created = Category.objects.get_or_create(
                name=category_name.strip()[:120]
            )
            post.category = post.category or category
            post.save(update_fields=["category"])

        for tag_name in tags:
            if not tag_name:
                continue
            tag, _created = Tag.objects.get_or_create(name=tag_name.strip()[:80])
            post.tags.add(tag)
