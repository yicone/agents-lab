"""Offline regression for repeated CLI pages crossing the task retention horizon."""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_cli import FakeMultica, task
from multica_board.changes import events_for_tasks
from multica_board.cli_runner import CliRunner
from multica_board.collector import CollectOptions, Collector, norm_task
from multica_board.store import Store

NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)
BOUNDARY = "2026-11-11T00:00:00Z"
OLD = "2026-11-10T23:59:59Z"


class TaskRetentionTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.clock = patch("multica_board.collector.utcnow", return_value=NOW)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def collector(self, rows, *, server="s", days=14, full=False):
        fake = FakeMultica(rows)
        runner = CliRunner(profile=server, _exec=fake, retries=1)
        return Collector(runner, self.store, server, CollectOptions(run_days=days, full=full)), fake

    def events(self):
        return self.store.query("SELECT server,workspace_id,resource_id,kind FROM changes ORDER BY seq")

    def test_three_rounds_do_not_resurrect_expired_terminal_tasks_or_grow_changes(self):
        for server in ("read-instance", "write-instance"):
            for full in (False, True):
                with self.subTest(server=server, full=full):
                    ws = str(full)
                    rows = [task(ws, status, "a", OLD, status=status)
                            for status in ("completed", "failed", "cancelled")]
                    collector, _ = self.collector({ws: {"tasks": {"a": rows}}}, server=server, full=full)
                    # Start baselined: otherwise the first snapshot hides the bug.
                    self.store.set_baseline(server, ws, "tasks:a")
                    sizes = []
                    written = []
                    self.store._conn.set_trace_callback(written.append)
                    for _ in range(3):
                        self.assertEqual(collector._tasks(ws, [{"id": "a"}]), (3, True))
                        sizes.append(len(self.events()))
                        self.assertEqual(self.store.query("SELECT * FROM tasks"), [])
                    self.store._conn.set_trace_callback(None)
                    self.assertEqual(sizes, [0, 0, 0])
                    self.assertFalse(any(q.startswith("INSERT OR REPLACE INTO tasks") for q in written))

    def test_mixed_boundaries_timezones_unknown_dates_and_active_tasks(self):
        dates = {
            "old": OLD, "equal": BOUNDARY, "new": "2026-11-11T00:00:01Z",
            "offset_old": "2026-11-11T07:59:59+08:00",
            "offset_equal": "2026-11-11T08:00:00+08:00",
            "offset_new": "2026-11-10T19:00:01-05:00",
            "fraction_old": "2026-11-10T23:59:59.999999Z",
            "fraction_new": "2026-11-11T00:00:00.000001Z",
            "missing": None, "empty": "", "invalid": "not-a-time",
            "naive": "2026-01-01T00:00:00", "bad_zone": "2026-01-01T00:00:00+99:00",
        }
        rows = [task("w", key, "a", value, status="failed") for key, value in dates.items()]
        for status in ("running", "queued", "dispatched", "waiting_local_directory", "unknown", None):
            rows.append(task("w", f"active-{status}", "b", OLD, status=status))
        collector, _ = self.collector({"w": {"tasks": {"a": rows[:len(dates)], "b": rows[len(dates):]}}})
        for agent in ("a", "b"):
            self.store.set_baseline("s", "w", f"tasks:{agent}")
        expected = {r["id"] for r in rows} - {"old", "offset_old", "fraction_old"}
        for _ in range(3):
            collector._tasks("w", [{"id": "a"}, {"id": "b"}])
            actual = {r["id"] for r in self.store.query("SELECT id FROM tasks")}
            self.assertEqual(actual, expected)
            self.assertEqual(len(self.events()), 2 * (len(dates) - 3) + 6)

    def test_valid_status_change_for_cached_long_running_task_emits_once(self):
        rows = [task("w", "long", "a", OLD, status="running"),
                task("w", "fresh", "a", "2026-12-10T00:00:00Z", status="running")]
        collector, fake = self.collector({"w": {"tasks": {"a": rows}}})
        # First snapshot baselines without events, including the long running task.
        collector._tasks("w", [{"id": "a"}])
        self.assertEqual(self.events(), [])
        self.assertEqual(len(self.store.query("SELECT id FROM tasks")), 2)
        for row in fake.workspaces["w"]["tasks"]["a"]:
            row.update(status="failed", completed_at="2026-12-11T00:00:00Z")
        counts = []
        for _ in range(3):
            collector._tasks("w", [{"id": "a"}])
            counts.append(len(self.events()))
        self.assertEqual(counts, [2, 2, 2])
        self.assertEqual({(e["resource_id"], e["kind"]) for e in self.events()},
                         {("long", "run_failed"), ("fresh", "run_failed")})
        self.assertEqual([r["id"] for r in self.store.query("SELECT id FROM tasks")], ["fresh"])

    def test_retention_scopes_and_custom_horizon(self):
        rows = [task("w", "same", "a", "2026-11-01T00:00:00Z", status="failed")]
        # run_days=30 means the existing max(2*run_days,30) policy retains 60 days.
        collector, _ = self.collector({"w": {"tasks": {"a": rows}}}, days=30)
        collector._tasks("w", [{"id": "a"}])
        self.store.upsert_tasks("other", "w", [norm_task(rows[0])])
        self.store.upsert_tasks("s", "other", [norm_task(rows[0])])
        self.store.prune_tasks("s", "w", BOUNDARY)
        self.assertEqual({(r["server"], r["workspace_id"]) for r in self.store.query("SELECT * FROM tasks")},
                         {("other", "w"), ("s", "other")})

    def test_new_events_and_same_ids_are_isolated_across_workspaces_and_agents(self):
        data = {ws: {"tasks": {agent: [task(ws, agent, agent, OLD, status="failed")]
                               for agent in ("a", "b")}} for ws in ("w1", "w2")}
        collector, fake = self.collector(data)
        agents = [{"id": "a"}, {"id": "b"}]
        for ws in data:
            collector._tasks(ws, agents)  # Baseline only, despite discarded pages.
            for agent in ("a", "b"):
                fake.workspaces[ws]["tasks"][agent].append(
                    task(ws, f"fresh-{agent}", agent, "2026-12-10T00:00:00Z", status="failed")
                )
        for _ in range(3):
            for ws in data:
                collector._tasks(ws, agents)
            self.assertEqual(len(self.events()), 8)  # run + run_failed per new task per workspace.
        self.assertEqual({(e["workspace_id"], e["resource_id"], e["kind"]) for e in self.events()},
                         {(ws, f"fresh-{a}", k) for ws in data for a in ("a", "b")
                          for k in ("run", "run_failed")})

    def test_store_guard_and_prune_share_policy_and_preserve_cached_status_update(self):
        # The store guard also works without a Collector and when observe=None.
        expired = norm_task(task("w", "old", "a", OLD, status="completed"))
        self.store.upsert_tasks("s", "w", [expired], retain_since=BOUNDARY)
        self.assertEqual(self.store.query("SELECT * FROM tasks"), [])
        self.store.upsert_tasks("s", "w", [expired])  # Legacy cached row.
        expired["status"] = "failed"
        for _ in range(3):
            self.store.upsert_tasks("s", "w", [expired], retain_since=BOUNDARY,
                                    observe=events_for_tasks, at="2026-12-11T00:00:00Z")
            self.store.prune_tasks("s", "w", BOUNDARY)
            self.assertEqual([(e["resource_id"], e["kind"]) for e in self.events()], [("old", "run_failed")])
            self.assertEqual(self.store.query("SELECT * FROM tasks"), [])

    def test_filter_does_not_stop_paging_on_a_mixed_or_filtered_page(self):
        # Preserve the existing scan/page cap and incoming item counts. Filtering
        # is a store concern, not a reason to mark a nonempty CLI page empty.
        rows = [task("w", f"old-{n}", "a", OLD, status="failed") for n in range(200)]
        rows.append(task("w", "active", "a", OLD, status="running"))
        collector, fake = self.collector({"w": {"tasks": {"a": rows}}})
        collector._agent_tasks("w", "a", "2026-01-01T00:00:00Z")
        self.assertEqual(len(fake.calls), 2)
        self.assertEqual([r["id"] for r in self.store.query("SELECT id FROM tasks")], ["active"])


if __name__ == "__main__":
    unittest.main()
