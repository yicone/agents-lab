"""Layers' status history must seek by workspace and kind without changing output."""

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multica_board.store import SCHEMA_VERSION, Store
from multica_board.views import Views

STATUS_SQL = ("SELECT resource_id, at, payload_json FROM changes "
              "WHERE server=? AND workspace_id=? AND kind='issue_status'")
LEGACY_SQL = STATUS_SQL.replace("FROM changes", "FROM changes INDEXED BY changes_server_workspace")


def populate_layers(store):
    store.set_workspaces("s", [{"id": "w", "slug": "acm-lab", "name": "ACM Lab"}])
    store.replace_snapshot("s", "w", "property_defs", [{
        "id": "p", "name": "主层", "type": "select",
        "options_json": json.dumps([{"id": "l2", "name": "L2 执行"}]),
    }])
    store.replace_snapshot("s", "w", "issues", [{
        "id": f"i{n}", "identifier": f"ACM-{n}", "title": f"Issue {n}",
        "status": "in_review", "status_category": "in_review",
        "properties_json": '{"p":"l2"}', "last_activity_at": "2026-12-01T00:00:00Z",
    } for n in range(5)])
    with store.tx() as conn:
        # Insert out-of-time order, identical timestamps, duplicates, malformed
        # JSON and non-object payloads. seq order must remain unchanged.
        for server, ws in (("s", "w"), ("s", "other"), ("other", "w")):
            for at, payload in (("2026-11-03T00:00:00Z", '{"status":"in_review"}'),
                                ("2026-11-01T00:00:00Z", '{"status":"blocked"}'),
                                ("2026-11-03T00:00:00Z", '{"status":"in_review"}'),
                                ("bad-time", '{"status":"in_review"}'),
                                ("2026-11-03T00:00:00Z", "[1]"),
                                ("2026-11-03T00:00:00Z", "{bad")):
                conn.execute("INSERT INTO changes(server,workspace_id,at,kind,resource_id,payload_json) "
                             "VALUES(?,?,?,'issue_status','i0',?)", (server, ws, at, payload))
        conn.execute("INSERT INTO changes(server,workspace_id,at,kind,resource_id,payload_json) "
                     "VALUES('s','w','2026-11-01T00:00:00Z','run','i0','{}')")


class LayersQueryTests(unittest.TestCase):
    def test_new_and_existing_schema_get_idempotent_index_without_data_loss(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.sqlite"
            store = Store(path)
            fresh_plan = " ".join(r["detail"] for r in store.query("EXPLAIN QUERY PLAN " + STATUS_SQL, ("s", "w")))
            self.assertIn("server=? AND workspace_id=? AND kind=?", fresh_plan)
            populate_layers(store)
            original = store.query("SELECT * FROM changes ORDER BY seq")
            store.close()
            # Exactly the pre-fix, same-version cache schema.
            conn = sqlite3.connect(path)
            conn.execute("DROP INDEX IF EXISTS changes_server_workspace_kind")
            conn.commit()
            conn.close()
            for _ in range(2):
                store = Store(path)
                try:
                    self.assertEqual(store.query("PRAGMA user_version")[0]["user_version"], SCHEMA_VERSION)
                    self.assertEqual(store.query("SELECT * FROM changes ORDER BY seq"), original)
                    plan = " ".join(r["detail"] for r in store.query("EXPLAIN QUERY PLAN " + STATUS_SQL, ("s", "w")))
                    self.assertIn("server=? AND workspace_id=? AND kind=?", plan)
                    self.assertNotIn("SCAN", plan)
                finally:
                    store.close()

    def test_layers_and_status_events_match_old_path_including_order_and_isolation(self):
        store = Store(":memory:")
        self.addCleanup(store.close)
        view = Views(store, "s", app_url="https://app.test", collect_interval_s=60)
        self.assertEqual(view._status_events("w"), {})
        absent = view.layers()
        self.assertIsNone(absent["workspace"])
        populate_layers(store)
        query = store.query

        def old_path(sql, params=()):
            if sql == STATUS_SQL:
                sql = LEGACY_SQL
            return query(sql, params)

        with patch.object(store, "query", side_effect=old_path):
            old_events = view._status_events("w")
            old_layers = view.layers()
        self.assertEqual(view._status_events("w"), old_events)
        self.assertEqual(view.layers(), old_layers)
        self.assertEqual(len(old_events["i0"]), 4)
        self.assertEqual(view._status_events("missing"), {})
        self.assertEqual(store.query(STATUS_SQL, ("s", "w")), store.query(LEGACY_SQL, ("s", "w")))


if __name__ == "__main__":
    unittest.main()
