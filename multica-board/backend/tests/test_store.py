import sqlite3
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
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


class _CountingLock:
    """RLock stand-in that counts how often the outermost holder lets go."""

    def __init__(self):
        self._inner = threading.RLock()
        self._depth = 0
        self.releases = 0

    def __enter__(self):
        self._inner.acquire()
        self._depth += 1
        return self

    def __exit__(self, *exc):
        self._depth -= 1
        if self._depth == 0:
            self.releases += 1
        self._inner.release()


def _iso_ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


class StorePruneChangesTests(unittest.TestCase):
    def _put(self, store, kind, days, count=1, server="s", workspace="w"):
        store.append_changes(server, workspace, [
            {"at": _iso_ago(days), "kind": kind, "resource_id": f"{kind}-{days}-{n}", "payload": {}}
            for n in range(count)
        ])

    def _kinds(self, store, server="s"):
        rows = store.query("SELECT kind, COUNT(*) AS n FROM changes WHERE server=? GROUP BY kind", (server,))
        return {r["kind"]: r["n"] for r in rows}

    def test_workspace_purge_uses_a_server_workspace_index(self):
        store = Store(":memory:")
        try:
            indexed = [
                [c[2] for c in store._conn.execute(f"PRAGMA index_info({idx[1]})")]
                for idx in store._conn.execute("PRAGMA index_list(changes)")
            ]
            self.assertIn(["server", "workspace_id"], indexed)
            plan = " ".join(
                str(r[3]) for r in store._conn.execute(
                    "EXPLAIN QUERY PLAN DELETE FROM changes WHERE server=? AND workspace_id=?", ("s", "w")
                )
            )
            self.assertIn("USING INDEX", plan)
            self.assertNotIn("SCAN", plan)
        finally:
            store.close()

    def test_run_kinds_keep_30_days_and_other_kinds_keep_90(self):
        store = Store(":memory:")
        try:
            for kind in ("run", "run_failed", "issue_status", "issue_assignee", "runtime"):
                self._put(store, kind, 40)
                self._put(store, kind, 100)
                self._put(store, kind, 5)
            self._put(store, "run", 40, server="other")
            deleted = store.prune_changes("s", _iso_ago(90), run_before_iso=_iso_ago(30))
            self.assertEqual(deleted, 5 + 2)
            self.assertEqual(self._kinds(store), {"run": 1, "run_failed": 1, "issue_status": 2, "issue_assignee": 2, "runtime": 2})
            self.assertEqual(self._kinds(store, "other"), {"run": 1})
            left_old = store.query("SELECT kind FROM changes WHERE server='s' AND at < ?", (_iso_ago(30),))
            self.assertEqual(sorted(r["kind"] for r in left_old), ["issue_assignee", "issue_status", "runtime"])
        finally:
            store.close()

    def test_without_run_cutoff_every_kind_uses_one_horizon(self):
        store = Store(":memory:")
        try:
            self._put(store, "run", 40)
            self._put(store, "run", 100)
            self.assertEqual(store.prune_changes("s", _iso_ago(90)), 1)
            self.assertEqual(self._kinds(store), {"run": 1})
        finally:
            store.close()

    def test_batches_release_the_lock_between_transactions(self):
        store = Store(":memory:")
        try:
            self._put(store, "run", 40, count=23)
            self._put(store, "issue_status", 100, count=7)
            store._lock = lock = _CountingLock()
            statements = []
            store._conn.set_trace_callback(statements.append)
            deleted = store.prune_changes("s", _iso_ago(90), run_before_iso=_iso_ago(30), batch_rows=10, max_rows=1000)
            store._conn.set_trace_callback(None)
            self.assertEqual(deleted, 30)
            deletes = [q for q in statements if q.startswith("DELETE")]
            self.assertEqual(len(deletes), 4)  # run: 10+10+3, other: 7
            self.assertTrue(all("LIMIT 10" in q for q in deletes[:3]), deletes)
            self.assertEqual(lock.releases, 4)
            self.assertEqual(self._kinds(store), {})
        finally:
            store.close()

    def test_per_call_cap_leaves_the_rest_for_the_next_call(self):
        store = Store(":memory:")
        try:
            self._put(store, "run", 40, count=25)
            args = ("s", _iso_ago(90))
            kwargs = {"run_before_iso": _iso_ago(30), "batch_rows": 10, "max_rows": 12}
            self.assertEqual(store.prune_changes(*args, **kwargs), 12)
            self.assertEqual(self._kinds(store), {"run": 13})
            self.assertEqual(store.prune_changes(*args, **kwargs), 12)
            self.assertEqual(store.prune_changes(*args, **kwargs), 1)
            self.assertEqual(self._kinds(store), {})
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
