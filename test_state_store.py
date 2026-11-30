import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

import state_store


class StateStoreTests(unittest.TestCase):
    def test_git_blob_sha_matches_git(self):
        self.assertEqual(
            state_store.git_blob_sha(b"hello\n"),
            "ce013625030ba8dba906f756967f9e9ca394464a",
        )

    def test_only_database_and_uploads_are_saved(self):
        self.assertEqual(state_store.safe_repo_path("rr.db"), "rr.db")
        self.assertEqual(state_store.safe_repo_path("uploads/sounds/a.wav"), "uploads/sounds/a.wav")
        self.assertIsNone(state_store.safe_repo_path("../.env"))
        self.assertIsNone(state_store.safe_repo_path("uploads/../../.env"))
        self.assertIsNone(state_store.safe_repo_path(".env"))

    def test_commit_marks_the_database_dirty(self):
        called = []
        connection = sqlite3.connect(":memory:")
        tracked = state_store.TrackingConnection(connection, lambda: called.append(True))
        tracked.execute("CREATE TABLE sample (id INTEGER)")
        tracked.commit()
        self.assertEqual(called, [True])
        connection.close()

    def test_restore_does_nothing_without_credentials(self):
        os.environ.pop("RR_STATE_TOKEN", None)
        os.environ.pop("RR_STATE_REPO", None)
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "rr.db"
            uploads = Path(temp) / "uploads"
            state_store.restore_state(database, uploads)
            self.assertFalse(database.exists())
            self.assertFalse(state_store._push_enabled)
