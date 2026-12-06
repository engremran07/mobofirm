"""Tests for analytics erasure migration."""

from __future__ import annotations

from django.db import connection
from django.db.migrations.exceptions import IrreversibleError
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder
from django.test import TransactionTestCase

ERASURE = ("ads", "0013_remove_raw_analytics_identifiers")


class AdsAnalyticsErasureMigrationTests(TransactionTestCase):
    """Ads analytics erasure migration tests."""

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_rollback_cannot_cross_the_raw_identifier_erasure(self):
        """The erasure's ``RunPython`` has no reverse, so Django refuses to undo it."""
        with self.assertRaises(IrreversibleError):
            MigrationExecutor(connection).migrate(
                [("ads", "0012_encrypt_ads_credentials")]
            )

        self.assertIn(ERASURE, MigrationRecorder(connection).applied_migrations())

    def test_rollback_to_the_erasure_itself_keeps_identifiers_erased(self):
        """Later ads migrations may still be rolled back down to the erasure."""
        MigrationExecutor(connection).migrate([ERASURE])

        self.assertIn(ERASURE, MigrationRecorder(connection).applied_migrations())
