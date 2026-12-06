"""Rollback of the TaggedItem.object_id expansion is guarded by the stored keys."""

from __future__ import annotations

from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.db.migrations.exceptions import IrreversibleError
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from apps.tags.models import Tag, TaggedItem

EXPANDED = ("tags", "0008_alter_taggeditem_object_id")
BEFORE = ("tags", "0007_deterministic_suggestions")


class TaggedItemObjectIdMigrationTests(TransactionTestCase):
    """Rolling back 0008 is allowed only while every key fits the integer column."""

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def _tag(self, object_id: str) -> None:
        tag = Tag.objects.create(name=f"Rollback {object_id}")
        TaggedItem.objects.create(
            tag=tag,
            content_type=ContentType.objects.get_for_model(Tag),
            object_id=object_id,
        )

    def test_a_non_numeric_key_blocks_the_rollback(self):
        """A UUID-style key cannot become an integer, so the rollback is refused."""
        self._tag("123")
        self._tag("0f1c6b9e-7d1a-4f43-9b3e-2a0d5c8e4f10")

        with self.assertRaisesRegex(IrreversibleError, "non-numeric"):
            MigrationExecutor(connection).migrate([BEFORE])

        applied = MigrationExecutor(connection).loader.applied_migrations
        self.assertIn(EXPANDED, applied)

    def test_numeric_keys_roll_back_to_the_integer_column(self):
        """With only integer keys the column converts back and the rows survive."""
        self._tag("42")

        executor = MigrationExecutor(connection)
        executor.migrate([BEFORE])

        applied = MigrationExecutor(connection).loader.applied_migrations
        self.assertNotIn(EXPANDED, applied)
        old_apps = executor.loader.project_state([BEFORE]).apps
        old_item = old_apps.get_model("tags", "TaggedItem")
        self.assertEqual(
            list(old_item.objects.values_list("object_id", flat=True)), [42]
        )
