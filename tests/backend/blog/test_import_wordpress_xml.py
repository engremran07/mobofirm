"""Tests for import wordpress XML."""

from __future__ import annotations

import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase

from apps.blog.models import Category, Post, PostStatus
from apps.tags.models import Tag
from apps.users.models import CustomUser


class WordPressImportXmlTests(SimpleTestCase):
    """Word press import XML tests."""

    def test_import_command_rejects_xml_entity_declarations(self):
        """Import command rejects XML entity declarations."""
        malicious = (
            '<!DOCTYPE rss [<!ENTITY payload "expanded-content">]>'
            "<rss><channel><item><title>&payload;</title></item></channel></rss>"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "malicious.xml"
            path.write_text(malicious, encoding="utf-8")

            with self.assertRaises(CommandError):
                call_command("import_wordpress", str(path))


class WordPressImportDryRunTests(TestCase):
    """Word press import dry run tests."""

    def test_dry_run_counts_posts_without_writing_imported_content(self):
        """Dry run counts posts without writing imported content."""
        source = (
            '<rss xmlns:wp="http://wordpress.org/export/1.2/"><channel>'
            "<item><title>Import preview</title>"
            "<wp:post_type>post</wp:post_type></item>"
            "<item><title>Skipped page</title>"
            "<wp:post_type>page</wp:post_type></item>"
            "</channel></rss>"
        )
        output = StringIO()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preview.xml"
            path.write_text(source, encoding="utf-8")

            call_command("import_wordpress", str(path), dry_run=True, stdout=output)

        self.assertIn("would import 1 posts", output.getvalue())
        self.assertEqual(Post.objects.count(), 0)
        self.assertEqual(Category.objects.count(), 0)
        self.assertEqual(Tag.objects.count(), 0)


class WordPressImportTests(TestCase):
    """Word press import tests."""

    def test_non_dry_run_requires_an_existing_author(self):
        """Non dry run requires an existing author."""
        source = (
            '<rss xmlns:wp="http://wordpress.org/export/1.2/">'
            "<channel><item><wp:post_type>post</wp:post_type></item></channel></rss>"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "posts.xml"
            path.write_text(source, encoding="utf-8")

            for author_email in (None, "missing@example.com"):
                with (
                    self.subTest(author_email=author_email),
                    self.assertRaises(CommandError),
                ):
                    call_command(
                        "import_wordpress",
                        str(path),
                        author_email=author_email,
                    )

        self.assertEqual(Post.objects.count(), 0)

    def test_import_creates_post_category_and_tag(self):
        """Import creates post category and tag."""
        author = CustomUser.objects.create_user(
            username="wordpress-author", email="author@example.com"
        )
        source = (
            '<rss xmlns:wp="http://wordpress.org/export/1.2/" '
            'xmlns:content="http://purl.org/rss/1.0/modules/content/">'
            "<channel><item><title>Imported &amp; checked</title>"
            "<content:encoded>A test article body.</content:encoded>"
            "<wp:post_type>post</wp:post_type>"
            "<wp:post_date>2024-01-02T03:04:05+00:00</wp:post_date>"
            "<wp:status>publish</wp:status>"
            '<category domain="category">Guides</category>'
            '<category domain="post_tag">Firmware</category>'
            "</item></channel></rss>"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "posts.xml"
            path.write_text(source, encoding="utf-8")

            call_command("import_wordpress", str(path), author_email=author.email)

        post = Post.objects.get(title="Imported & checked")
        self.assertEqual(post.body, "A test article body.")
        self.assertEqual(post.status, PostStatus.PUBLISHED)
        self.assertEqual(post.author, author)
        assert post.category is not None
        self.assertEqual(post.category.name, "Guides")
        self.assertEqual(list(post.tags.values_list("name", flat=True)), ["Firmware"])
