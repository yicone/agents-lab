import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multica_board.store import SCHEMA_VERSION, Store  # noqa: E402


class StoreMigrationTests(unittest.TestCase):
    def test_skill_hash_is_added_without_discarding_existing_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cache.sqlite3"
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE workspace_skills (server TEXT, workspace_id TEXT, id TEXT, name TEXT, description TEXT, labels_json TEXT, updated_at TEXT, PRIMARY KEY(server, workspace_id, id))")
            conn.execute("INSERT INTO workspace_skills (server,workspace_id,id,name) VALUES ('test','w','s','demo')")
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            conn.commit()
            conn.close()
            for _ in range(2):
                store = Store(path)
                try:
                    row = store.query("SELECT * FROM workspace_skills")[0]
                    self.assertEqual(row["name"], "demo")
                    self.assertIsNone(row["content_hash"])
                finally:
                    store.close()

    def test_store_migrates_old_tasks_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cache.sqlite3"
            conn = sqlite3.connect(path)
            conn.executescript(
                """
                CREATE TABLE tasks (
                  server TEXT NOT NULL, workspace_id TEXT NOT NULL, id TEXT NOT NULL,
                  agent_id TEXT, runtime_id TEXT, issue_id TEXT, kind TEXT, status TEXT,
                  attempt INTEGER, max_attempts INTEGER,
                  created_at TEXT, dispatched_at TEXT, started_at TEXT, completed_at TEXT,
                  error_summary TEXT, error_kind TEXT,
                  PRIMARY KEY (server, workspace_id, id)
                );
                PRAGMA user_version=5;
                """
            )
            conn.close()

            store = Store(path)
            try:
                columns = {row[1] for row in store._conn.execute("PRAGMA table_info(tasks)")}
                self.assertIn("failure_reason", columns)
                store.upsert_tasks("server", "workspace", [{"id": "task-1", "failure_reason": "quota"}])
                self.assertEqual(store.query("SELECT failure_reason FROM tasks")[0]["failure_reason"], "quota")
            finally:
                store.close()


class StoreChangeBoundsTests(unittest.TestCase):
    def _insert(self, store, server, count):
        store.append_changes(server, "w", [
            {"at": "2026-11-30T00:00:00Z", "kind": "k", "resource_id": f"r{n}", "payload": {}}
            for n in range(count)
        ])

    def test_bounds_values_and_server_scope(self):
        store = Store(":memory:")
        try:
            self.assertEqual(store.change_bounds("s"), (0, None))
            self._insert(store, "other", 3)
            self.assertEqual(store.change_bounds("s"), (0, None))
            self._insert(store, "s", 1)
            self.assertEqual(store.change_bounds("s"), (4, 4))
            self._insert(store, "s", 3)
            self._insert(store, "other", 2)
            self.assertEqual(store.change_bounds("s"), (7, 4))
            self.assertEqual(store.change_bounds("other"), (9, 1))
            page = store.fetch_changes("s", after_seq=None, after_at=None, limit=2)
            self.assertEqual((page["tip"], page["oldest"], len(page["rows"])), (7, 4, 2))
        finally:
            store.close()

    def test_bounds_never_combines_min_and_max_in_one_statement(self):
        store = Store(":memory:")
        try:
            self._insert(store, "s", 5)
            statements = []
            store._conn.set_trace_callback(statements.append)
            store.change_bounds("s")
            store.fetch_changes("s", after_seq=None, after_at=None, limit=1)
            store._conn.set_trace_callback(None)
            aggregates = [q for q in statements if "MIN(seq)" in q or "MAX(seq)" in q]
            self.assertEqual(len(aggregates), 4)
            for sql in aggregates:
                self.assertFalse("MIN(seq)" in sql and "MAX(seq)" in sql, sql)
        finally:
            store.close()

    def test_bounds_cost_does_not_scale_with_server_rows(self):
        # EXPLAIN QUERY PLAN reports the same covering-index SEARCH for both the
        # slow combined query and the fast split ones, so count VDBE steps instead.
        store = Store(":memory:")
        try:
            self._insert(store, "s", 5000)
            steps = [0]

            def tick():
                steps[0] += 1
                return 0

            store._conn.set_progress_handler(tick, 1)
            self.assertEqual(store.change_bounds("s"), (5000, 1))
            store._conn.set_progress_handler(None, 1)
            self.assertLess(steps[0], 500)
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
