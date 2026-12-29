"""Routing, missing-credential fallback, actor gate, system comments, circuit alerts."""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import agent_delivery as ad  # noqa: E402
import netfail as nf  # noqa: E402
import outbox as ob  # noqa: E402
import sync_install  # noqa: E402

NOW = datetime(2026, 11, 6, 8, 0, tzinfo=timezone.utc)
PIGI = "2b6f96c1-d0a4-49cb-8472-7a301a42b7bf"
ATLAS = "ad48897b-bd8e-4268-8ee7-e1ede97e48d8"
RESEARCH = "c5266ff4-1dce-45c2-b865-675d09a3473c"
URL_RE = re.compile(r"https?://", re.I)
BEARER_RE = re.compile(r"bearer\s+[A-Za-z0-9]", re.I)
HOOK_RE = re.compile(r"hooks\.slack\.com|xox[baprs]-", re.I)
REQUIRED_WORKSPACES = {
    "clipvibe", "yicone-brand", "storage-backup", "english-study", "aimaiai",
    "elder-oasis", "sprout-coach", "podcast-foundry", "posts-rebuild",
    "acm-lab", "news-for-me",
}


def load_routes():
    return json.loads((ROOT / "routes.json").read_text(encoding="utf-8"))


def route_for(routes, slug, project_id):
    return ob.matched_route(routes, slug, project_id)


def load_bridge():
    spec = importlib.util.spec_from_file_location(
        "multica_status_bridge_under_test", ROOT / "multica-status-bridge.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ResolveDestTests(unittest.TestCase):
    def setUp(self):
        self.routes = load_routes()

    def dest(self, **change):
        return ob.resolve_dest(change, self.routes)

    def test_priority_project_then_title_then_failure_then_workspace(self):
        self.assertEqual(self.dest(
            kind="status", project_id=ATLAS, workspace_slug="acm-lab", title="调研 Atlas 术语",
        ), ("atlas-pm", "project"))
        self.assertEqual(self.dest(
            kind="status", project_id=ATLAS, workspace_slug="acm-lab", title="Bot 描述入 Git：Atlas PM",
        ), ("steward", "title"))
        self.assertEqual(self.dest(
            kind="run_failed", workspace_slug="acm-lab", title="调研 memory",
        ), ("agent-research", "title"))
        self.assertEqual(self.dest(
            kind="run_failed", workspace_slug="acm-lab", title="普通故障",
        ), ("multica-ops", "platform_failure"))
        self.assertEqual(self.dest(
            kind="status", workspace_slug="aimaiai", title="上架", new_status="in_review",
        ), ("aimaiai-pm", "workspace"))
        self.assertEqual(self.dest(
            kind="parse_failed", workspace_slug="aimaiai", title="bad json",
        ), ("steward", "platform_failure"))
        self.assertEqual(self.dest(
            kind="status", workspace_slug="unknown-space", title="x",
        ), ("steward", "fallback"))

    def test_project_prefixes_and_news_titles(self):
        self.assertEqual(self.dest(
            kind="run_failed", project_id=PIGI, workspace_slug="acm-lab", title="发送失败",
        )[0], "pigi-pm")
        self.assertEqual(self.dest(
            kind="status", project_id=RESEARCH, workspace_slug="acm-lab", title="实验",
        )[0], "agent-research")
        self.assertEqual(self.dest(
            kind="status", project_id="091a2815-1234-5678-9abc-def012345678",
            workspace_slug="acm-lab", title="开源",
        )[0], "oss-watch")
        self.assertEqual(self.dest(
            kind="status", project_id="e932a979-0000-4000-8000-000000000001",
            workspace_slug="sprout-coach", title="小程序",
        )[0], "sprout-planet-pm")
        self.assertEqual(self.dest(
            kind="status", project_id="97b619ff-aaaa-bbbb-cccc-ddddeeeeffff",
            workspace_slug="news-for-me", title="其他",
        )[0], "oss-watch")
        self.assertEqual(self.dest(
            kind="status", project_id="5d090c76-1111-2222-3333-444444444444",
            workspace_slug="news-for-me", title="其他",
        )[0], "agent-research")
        self.assertEqual(self.dest(
            kind="status", workspace_slug="news-for-me", title="AI Agent 日报 11-06",
        )[0], "agent-research")
        self.assertEqual(self.dest(
            kind="status", workspace_slug="news-for-me", title="今日 GitHub 热榜",
        )[0], "oss-watch")
        self.assertEqual(self.dest(
            kind="status", workspace_slug="news-for-me", title="普通资讯",
        ), ("info-pipeline", "workspace"))

    def test_no_project_title_fallbacks_and_workspaces(self):
        self.assertEqual(self.dest(
            kind="status", workspace_slug="acm-lab", title="Atlas 验收单",
        )[0], "atlas-pm")
        self.assertEqual(self.dest(
            kind="status", workspace_slug="acm-lab", title="Pigi 可行性",
        )[0], "pigi-pm")
        expected = {
            "clipvibe": "clipvibe-pm",
            "yicone-brand": "brand-pm",
            "storage-backup": "storage-backup",
            "english-study": "english-study",
            "elder-oasis": "eo-pm",
            "podcast-foundry": "secretary",
            "posts-rebuild": "secretary",
            "sprout-coach": "sprout-coach",
        }
        for slug, ref in expected.items():
            self.assertEqual(self.dest(kind="status", workspace_slug=slug, title="状态")[0], ref, slug)
        self.assertTrue(REQUIRED_WORKSPACES <= set(self.routes["workspaces"]))

    def test_resolve_dest_does_not_raise_on_bad_routes(self):
        self.assertEqual(ob.resolve_dest({"kind": "status"}, {"projects": ["bad"]}), ("steward", "fallback"))


class MissingCredTests(unittest.TestCase):
    def test_hold_keeps_the_item_and_does_not_burn_attempts(self):
        routes = load_routes()
        box = ob.empty_outbox()
        change = {
            "kind": "status", "issue_id": "issue-pigi", "new_status": "in_review",
            "project_id": PIGI, "workspace_slug": "acm-lab", "title": "Pigi inbox",
            "updated_at": ob.iso(NOW),
        }
        self.assertEqual(ob.enqueue(box, change, NOW, routes=routes), "added")
        item = next(iter(box["items"].values()))
        self.assertEqual(item["dest"], "pigi-pm")

        def poster_for(dest):
            def poster(_payloads):
                if dest == "pigi-pm":
                    return None, None, "no_cred"
                raise AssertionError(dest)
            return poster

        logs = ob.drain(
            box, routes=routes, now=NOW, poster=lambda *_: (200, None, None),
            poster_for=poster_for, route_for=route_for,
        )
        self.assertEqual(item["attempts"], 0)
        self.assertEqual(item["status"], "pending")
        self.assertEqual(item["hold_reason"], "no_cred")
        self.assertTrue(any("hold dest=pigi-pm reason=no_cred" in line for line in logs))
        ob.drain(
            box, routes=routes, now=NOW, poster=lambda *_: (200, None, None),
            poster_for=poster_for, route_for=route_for,
        )
        self.assertEqual(item["attempts"], 0)
        self.assertEqual(item["status"], "pending")

    def test_fallback_moves_to_a_configured_dest_without_raising(self):
        routes = {
            "fanout": "send",
            "steward_dest": "steward",
            "missing_cred": {"default": "fallback", "fallback_dest": "steward"},
            "platform_failure": {"dest": "multica-ops"},
            "workspaces": {"acm-lab": {"endpoint_ref": "steward"}},
        }
        box = ob.empty_outbox()
        change = {
            "kind": "run_failed", "issue_id": "ops-1", "workspace_slug": "acm-lab",
            "title": "daemon down", "updated_at": ob.iso(NOW),
        }
        self.assertEqual(ob.resolve_dest(change, routes), ("multica-ops", "platform_failure"))
        ob.enqueue(box, change, NOW, routes=routes)
        calls = []

        def poster_for(dest):
            def poster(_payloads):
                calls.append(dest)
                if dest == "multica-ops":
                    return None, None, "no_cred"
                if dest == "steward":
                    return 200, None, None
                raise AssertionError(dest)
            return poster

        logs = ob.drain(
            box, routes=routes, now=NOW, poster=lambda *_: (500, None, "error"),
            poster_for=poster_for, route_for=route_for,
        )
        item = next(iter(box["items"].values()))
        self.assertEqual(item["dest"], "steward")
        self.assertEqual(item["status"], "accepted")
        self.assertEqual(item["attempts"], 1)
        self.assertIn("multica-ops", calls)
        self.assertIn("steward", calls)
        self.assertTrue(any("fallback dest=multica-ops to=steward reason=no_cred" in line for line in logs))

    def test_fallback_without_cred_holds_instead_of_looping(self):
        routes = {
            "fanout": "send",
            "missing_cred": {"default": "fallback", "fallback_dest": "steward"},
            "platform_failure": {"dest": "multica-ops"},
        }
        box = ob.empty_outbox()
        ob.enqueue(box, {
            "kind": "net_alert", "issue_id": "n1", "workspace_slug": "acm-lab",
            "title": "timeout", "updated_at": ob.iso(NOW),
        }, NOW, routes=routes)

        def poster_for(_dest):
            return lambda _payloads: (None, None, "no_cred")

        ob.drain(
            box, routes=routes, now=NOW, poster=lambda *_: (None, None, "no_cred"),
            poster_for=poster_for, route_for=route_for,
        )
        item = next(iter(box["items"].values()))
        self.assertEqual(item["attempts"], 0)
        self.assertEqual(item["status"], "pending")
        self.assertEqual(item["hold_reason"], "no_cred")
        self.assertEqual(item["dest"], "steward")


class ActorAndDeliveryTests(unittest.TestCase):
    def test_only_the_latest_agent_actor_is_queued(self):
        member_latest = [
            {"id": "1", "action": "status_changed", "created_at": "2026-11-06T01:00:00Z",
             "actor_type": "agent", "details": {"to": "in_review"}},
            {"id": "2", "action": "status_changed", "created_at": "2026-11-06T02:00:00Z",
             "actor_type": "member", "details": {"to": "in_review"}},
        ]
        self.assertEqual(ob.latest_status_actor(member_latest, "in_review"), "member")
        self.assertFalse(ob.status_actor_allows("in_review", "member"))
        earlier_agent = {
            "id": "agent-early", "action": "status_changed", "actor_type": "agent",
            "created_at": "2026-11-06T03:00:00Z", "details": {"to": "in_review"},
        }
        later_member = {
            "id": "member-late", "action": "status_changed", "actor_type": "member",
            "created_at": "2026-11-06T03:00:00.100Z", "details": {"to": "in_review"},
        }
        self.assertEqual(ob.latest_status_actor([earlier_agent, later_member], "in_review"), "member")
        self.assertEqual(ob.latest_status_actor([later_member, earlier_agent], "in_review"), "member")
        offset_member = dict(later_member, created_at="2026-11-06T03:00:00.100+00:00")
        self.assertEqual(ob.latest_status_actor([earlier_agent, offset_member], "in_review"), "member")
        later_agent = dict(earlier_agent, id="agent-late", created_at="2026-11-06T03:00:00.100Z")
        earlier_member = dict(later_member, id="member-early", created_at="2026-11-06T03:00:00Z")
        self.assertEqual(ob.latest_status_actor([earlier_member, later_agent], "in_review"), "agent")
        self.assertFalse(ob.status_actor_allows("blocked", "member"))
        agent_latest = [
            {"id": "1", "action": "status_changed", "created_at": "2026-11-06T01:00:00Z",
             "actor_type": "member", "details": {"to": "blocked"}},
            {"id": "2", "action": "status_changed", "created_at": "2026-11-06T03:00:00Z",
             "actor_type": "agent", "details": {"to": "blocked"}},
        ]
        self.assertEqual(ob.latest_status_actor(agent_latest, "blocked"), "agent")
        self.assertTrue(ob.status_actor_allows("blocked", "agent"))
        self.assertTrue(ob.status_actor_allows("in_progress", "member"))
        self.assertIsNone(ob.latest_status_actor([], "in_review"))
        self.assertFalse(ob.status_actor_allows("in_review", None))

    def test_system_comment_is_not_a_delivery(self):
        base = {
            "issue_id": "issue-1", "identifier": "ACM-909", "title": "bridge",
            "status": "in_progress", "assignee_type": "agent", "assignee_id": "builder",
            "workspace_slug": "acm-lab", "comments": [{
                "id": "c-sys", "author_type": "agent", "author_id": "builder",
                "created_at": "2026-11-06T08:00:00Z", "content": "CLI exited 1",
                "is_new": True, "comment_type": "system",
            }],
            "runs": [{
                "id": "r1", "agent_id": "builder", "status": "completed",
                "completed_at": "2026-11-06T08:00:05Z", "is_new": True,
            }],
        }
        self.assertIsNone(ad.collect_for_issue(base))
        decision = ad.decide_delivery(
            status="in_progress", assignee_type="agent", assignee_id="builder",
            comments=[{
                "id": "c2", "author_type": "agent", "author_id": "builder",
                "created_at": "2026-11-06T08:00:00Z", "content": "process failed",
                "is_new": True, "type": "system",
            }],
            runs=[], transitions=[],
        )
        self.assertEqual(decision["action"], "skip")
        self.assertEqual(decision["reason"], "system")

    def test_bridge_wires_the_actor_gate_and_comment_type(self):
        text = (ROOT / "multica-status-bridge.py").read_text(encoding="utf-8")
        self.assertIn("status_actor_allows", text)
        self.assertIn("consider_status", text)
        self.assertIn("hold_pending_issues", text)
        self.assertIn("comment_type", text)
        self.assertIn("saved_cursor", text)


class TimelineCursorTests(unittest.TestCase):
    def bridge(self):
        return load_bridge()

    def test_two_timeouts_then_recovery_notifies_and_rereads_timeline(self):
        bridge = self.bridge()
        prev_row = {"s": "in_progress", "a": "2026-11-05T00:00:00Z", "w": "ws"}
        observed = {"s": "in_review", "a": "2026-11-06T03:00:00.250Z", "w": "ws"}
        stored = {"issue-1": dict(prev_row)}
        cursor = "2026-11-06T01:00:00Z"
        tick = "2026-11-06T04:00:00Z"
        calls = []

        def fetch(_wid, iid):
            calls.append(iid)
            if len(calls) < 3:
                raise subprocess.TimeoutExpired("multica", 90)
            return ({
                "items": [{
                    "action": "status_changed",
                    "actor_type": "agent",
                    "created_at": "2026-11-06T03:00:00.250Z",
                    "details": {"to": "in_review", "from": "in_progress"},
                }],
                "has_more": False,
            }, "", None)

        actions = []
        for _ in range(3):
            try:
                fetched = fetch("ws", "issue-1")
            except Exception as exc:
                fetched = (None, "", exc)
            decision = bridge.consider_status("in_review", fetched)
            actions.append(decision["action"])
            snap = {"issue-1": dict(observed)}
            pending = ["issue-1"] if decision["action"] == "pending" else []
            bridge.hold_pending_issues(snap, stored, pending)
            cursor = bridge.saved_cursor(cursor, tick, pending)
            if decision["action"] == "pending":
                self.assertEqual(snap["issue-1"]["s"], "in_progress")
                self.assertEqual(snap["issue-1"]["a"], "2026-11-05T00:00:00Z")
                self.assertEqual(cursor, "2026-11-06T01:00:00Z")
            else:
                stored = snap
        self.assertEqual(calls, ["issue-1", "issue-1", "issue-1"])
        self.assertEqual(actions, ["pending", "pending", "send"])
        self.assertEqual(stored["issue-1"]["s"], "in_review")
        self.assertEqual(cursor, tick)

    def test_empty_timeout_has_more_and_stderr_do_not_advance(self):
        bridge = self.bridge()
        prev_row = {"s": "in_progress", "a": "2026-11-05T00:00:00Z", "w": "ws"}
        observed = {"s": "blocked", "a": "2026-11-06T03:00:00Z", "w": "ws"}
        agent = {
            "action": "status_changed", "actor_type": "agent",
            "created_at": "2026-11-06T02:00:00Z", "details": {"to": "blocked"},
        }
        cases = [
            (None, "", None, "empty"),
            (None, "", subprocess.TimeoutExpired("multica", 90), "unavailable"),
            ({"items": [agent], "has_more": True}, "", None, "has_more"),
            ({"timeline": [agent], "has_more": False}, "warning: status_changed history truncated\n", None, "truncated"),
        ]
        for payload, stderr, err, reason in cases:
            decision = bridge.consider_status("blocked", (payload, stderr, err))
            self.assertEqual(decision["action"], "pending", reason)
            self.assertEqual(decision["reason"], reason)
            snap = {"issue-1": dict(observed)}
            bridge.hold_pending_issues(snap, {"issue-1": dict(prev_row)}, ["issue-1"])
            self.assertEqual(snap["issue-1"]["s"], "in_progress")
            self.assertEqual(bridge.saved_cursor("2026-11-06T01:00:00Z", "2026-11-06T04:00:00Z", ["issue-1"]),
                             "2026-11-06T01:00:00Z")

    def test_later_member_page_is_not_sent_after_a_partial_page(self):
        bridge = self.bridge()
        earlier_agent = {
            "id": "a", "action": "status_changed", "actor_type": "agent",
            "created_at": "2026-11-06T03:00:00Z", "details": {"to": "in_review"},
        }
        later_member = {
            "id": "m", "action": "status_changed", "actor_type": "member",
            "created_at": "2026-11-06T03:00:00.100Z", "details": {"to": "in_review"},
        }
        partial = bridge.judge_timeline({"items": [earlier_agent], "has_more": True}, "", "in_review")
        self.assertEqual(partial["action"], "pending")
        self.assertEqual(partial["reason"], "has_more")
        done = bridge.judge_timeline(
            {"events": [earlier_agent, later_member], "has_more": False}, "", "in_review",
        )
        self.assertEqual(done["action"], "skip")
        self.assertEqual(done["actor"], "member")
        snap = {"issue-1": {"s": "in_review", "a": "2026-11-06T03:00:00.100Z"}}
        bridge.hold_pending_issues(snap, {"issue-1": {"s": "in_progress", "a": "2026-11-05T00:00:00Z"}}, [])
        self.assertEqual(snap["issue-1"]["s"], "in_review")

    def test_complete_timeline_without_a_matching_event_stays_pending_until_agent(self):
        bridge = self.bridge()
        prev_row = {"s": "in_progress", "a": "2026-11-05T00:00:00Z", "w": "ws"}
        observed = {"s": "in_review", "a": "2026-11-06T03:00:00.250Z", "w": "ws"}
        agent_event = {
            "action": "status_changed", "actor_type": "agent",
            "created_at": "2026-11-06T03:00:00.250Z",
            "details": {"to": "in_review", "from": "in_progress"},
        }
        unrelated = [
            {"action": "commented", "actor_type": "agent", "created_at": "2026-11-06T03:00:00Z"},
            {"action": "status_changed", "actor_type": "agent", "created_at": "2026-11-06T02:00:00Z",
             "details": {"to": "in_progress"}},
        ]
        recovered = {"items": [agent_event], "has_more": False}
        sequences = [
            ([], recovered),
            ({"items": []}, recovered),
            ({"items": unrelated, "has_more": False}, {"items": unrelated + [agent_event], "has_more": False}),
        ]
        for first, second in sequences:
            calls = []
            stored = {"issue-1": dict(prev_row)}
            cursor = "2026-11-06T01:00:00Z"
            tick = "2026-11-06T04:00:00Z"
            actions = []
            reasons = []

            def fetch(_wid, iid, pages=(first, second)):
                calls.append(iid)
                return pages[len(calls) - 1], "", None

            for _ in range(2):
                decision = bridge.consider_status("in_review", fetch("ws", "issue-1"))
                actions.append(decision["action"])
                reasons.append(decision["reason"])
                snap = {"issue-1": dict(observed)}
                pending = ["issue-1"] if decision["action"] == "pending" else []
                bridge.hold_pending_issues(snap, stored, pending)
                cursor = bridge.saved_cursor(cursor, tick, pending)
                if decision["action"] == "pending":
                    self.assertEqual(decision["reason"], "no_event")
                    self.assertEqual(snap["issue-1"]["s"], "in_progress")
                    self.assertEqual(snap["issue-1"]["a"], "2026-11-05T00:00:00Z")
                    self.assertEqual(cursor, "2026-11-06T01:00:00Z")
                else:
                    self.assertEqual(decision["actor"], "agent")
                    stored = snap
            self.assertEqual(calls, ["issue-1", "issue-1"])
            self.assertEqual(actions, ["pending", "send"])
            self.assertEqual(reasons, ["no_event", "ok"])
            self.assertEqual(stored["issue-1"]["s"], "in_review")
            self.assertEqual(cursor, tick)


class CircuitAndFirstFailureTests(unittest.TestCase):
    def _drain(self, box, routes, poster):
        return ob.drain(
            box, routes=routes, now=NOW, poster=poster, route_for=lambda *_: {},
        )

    def test_alert_starts_after_thirty_minutes_and_logs_once(self):
        box = ob.empty_outbox()
        circuit = ob.circuit_of(box, "atlas-pm")
        circuit["state"] = "open"
        circuit["opened_at"] = ob.iso(NOW - timedelta(seconds=1800))
        circuit["next_probe_at"] = ob.iso(NOW + timedelta(hours=1))
        circuit["last_http"] = 400
        routes = {"fanout": "send", "circuit_alert_after_sec": 1800}
        logs = self._drain(box, routes, lambda *_: (200, None, None))
        self.assertFalse(any("circuit alert" in line for line in logs))
        circuit["opened_at"] = ob.iso(NOW - timedelta(seconds=1801))
        circuit["alerted_over_threshold"] = None
        logs = self._drain(box, routes, lambda *_: (200, None, None))
        alerts = [line for line in logs if line.startswith("circuit alert dest=atlas-pm")]
        self.assertEqual(len(alerts), 1)
        self.assertIn("open_sec=1801", alerts[0])
        self.assertIn("threshold_sec=1800", alerts[0])
        self.assertIn("last_http=400", alerts[0])
        logs = self._drain(box, routes, lambda *_: (200, None, None))
        self.assertFalse(any("circuit alert" in line for line in logs))

    def test_first_post_failure_records_exception_type_without_the_message(self):
        box = ob.empty_outbox()
        ob.enqueue(box, {
            "kind": "status", "issue_id": "i-fail", "new_status": "in_review",
            "workspace_slug": "clipvibe", "title": "状态", "updated_at": ob.iso(NOW),
        }, NOW, dest="clipvibe-pm", dest_reason="workspace")

        def poster(_payloads):
            raise TimeoutError("synthetic-failure")

        logs = self._drain(box, {"fanout": "send"}, poster)
        item = next(iter(box["items"].values()))
        self.assertEqual(item["attempts"], 1)
        self.assertEqual(item["last_error_type"], "TimeoutError")
        self.assertEqual(item["status"], "pending")
        joined = "\n".join(logs)
        self.assertIn("first_failure dest=clipvibe-pm", joined)
        self.assertIn("error_type=TimeoutError", joined)
        self.assertNotIn("synthetic-failure", joined)
        ob.drain(box, routes={"fanout": "send"}, now=NOW + timedelta(hours=2),
                 poster=poster, route_for=lambda *_: {})
        self.assertEqual(item["last_error_type"], "TimeoutError")
        self.assertEqual(item["attempts"], 2)

    def test_transport_helper_returns_exception_type(self):
        bridge = load_bridge()
        status, _retry, kind, exc_type = bridge.http_post(
            "http" + "://127.0.0.1:1/unused", [], timeout=1,
        )
        self.assertIsNone(status)
        self.assertIn(kind, ("timeout", "network_error"))
        self.assertTrue(exc_type)
        self.assertNotIn("127.0.0.1", str(exc_type))


class SanitizedRoutesTests(unittest.TestCase):
    def test_example_matches_routes_and_tree_has_no_credentials(self):
        routes = (ROOT / "routes.json").read_bytes()
        example = (ROOT / "routes.example.json").read_bytes()
        self.assertEqual(routes, example)
        for path in ROOT.rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            self.assertIsNone(URL_RE.search(text), path.name)
            self.assertIsNone(BEARER_RE.search(text), path.name)
            self.assertIsNone(HOOK_RE.search(text), path.name)
        data = json.loads(routes)
        self.assertEqual(data["fanout"], "send")
        for ref, spec in data["endpoints"].items():
            self.assertEqual(set(spec), {"bot", "bot_id", "routine"}, ref)


class InstallTests(unittest.TestCase):
    def test_dry_run_is_the_default_and_apply_backs_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bins, mods, cfg = root / "bin", root / "mod", root / "cfg"
            args = ["--bin-dir", str(bins), "--module-dir", str(mods), "--config-dir", str(cfg)]
            self.assertEqual(sync_install.main(args), 0)
            self.assertFalse(bins.exists())
            self.assertFalse(mods.exists())
            self.assertFalse(cfg.exists())
            self.assertEqual(sync_install.main(["--apply", *args]), 0)
            self.assertTrue((bins / "multica-status-bridge.py").is_file())
            self.assertTrue((mods / "outbox.py").is_file())
            self.assertTrue((mods / "agent_delivery.py").is_file())
            self.assertIn("fanout", (cfg / "routes.json").read_text(encoding="utf-8"))
            (cfg / "routes.json").write_text("{}\n", encoding="utf-8")
            self.assertEqual(sync_install.main(["--apply", *args]), 0)
            backups = list(cfg.glob("routes.json.bak-*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), "{}\n")
            self.assertIn("fanout", (cfg / "routes.json").read_text(encoding="utf-8"))
            self.assertFalse(list(root.rglob("*.plist")))

    def test_apply_refuses_a_routes_file_with_a_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "src"
            shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns("tests", "__pycache__"))
            bad = "http" + "s://example.invalid/hook"
            (source / "routes.json").write_text(json.dumps({"fanout": "send", "gone": bad}), encoding="utf-8")
            bins = root / "bin"
            with self.assertRaises(SystemExit) as caught:
                sync_install.main([
                    "--apply", "--source", str(source),
                    "--bin-dir", str(bins),
                    "--module-dir", str(root / "mod"),
                    "--config-dir", str(root / "cfg"),
                ])
            self.assertIn("secret scan", str(caught.exception))
            self.assertNotIn(bad, str(caught.exception))
            self.assertFalse(bins.exists())


class ApprovalRequestTests(unittest.TestCase):
    DISPATCHER = ad.DISPATCHER_ID
    OTHER = "55a9164f-ddd3-4ca8-a6a5-13b14e2e6bca"

    def _comment(self, **kw):
        row = {
            "id": "c-new",
            "author_type": "agent",
            "author_id": self.DISPATCHER,
            "created_at": "2026-11-18T04:52:49Z",
            "content": "需要你做：批准 ACM-987 由「调研 · Codex」指派开工，仅交付设计与验收口径。",
            "is_new": True,
        }
        row.update(kw)
        return row

    def _issue(self, comments, **kw):
        issue = {
            "issue_id": "01a1ece5-bceb-7bbf-a007-fac83467dd2e",
            "identifier": "ACM-987",
            "title": "多 agent 关键写入",
            "status": "todo",
            "assignee_type": None,
            "assignee_id": None,
            "workspace_slug": "acm-lab",
            "comments": comments,
            "runs": [],
        }
        issue.update(kw)
        return issue

    def test_unassigned_dispatcher_approval_is_notified(self):
        issue = self._issue([self._comment()])
        decision = ad.decide_approval_request(status="todo", comments=issue["comments"])
        self.assertEqual(decision["action"], "notify")
        self.assertEqual(decision["reason"], "approval_request")
        change = ad.collect_approval_request(issue)
        self.assertIsNotNone(change)
        self.assertEqual(change["kind"], "agent_delivery")
        self.assertEqual(change["reason"], "approval_request")
        self.assertEqual(change["delivery"], "send")
        self.assertEqual(change["event_id"], "agent_delivery:c-new")
        self.assertIsNone(ad.collect_for_issue(issue))

    def test_member_selection_request_is_not_notified(self):
        comments = [self._comment(
            id="c-member",
            author_type="member",
            author_id="6da98acd-e914-4724-ae6e-517fcfeb0947",
            created_at="2026-11-18T04:33:59Z",
            content="[@副调度](mention://agent/%s) 请为本单做首次选派。" % self.DISPATCHER,
        )]
        decision = ad.decide_approval_request(status="todo", comments=comments)
        self.assertEqual(decision["action"], "skip")
        self.assertEqual(decision["reason"], "none")
        self.assertIsNone(ad.collect_approval_request(self._issue(comments)))
        self.assertEqual(ad.skip_reason_for_unassigned(comments), "member_comment_only")

    def test_todo_create_without_comments_is_silent(self):
        decision = ad.decide_approval_request(status="todo", comments=[])
        self.assertEqual(decision, {"action": "skip", "reason": "none"})
        self.assertIsNone(ad.skip_reason_for_unassigned([]))
        self.assertIsNone(ad.collect_approval_request(self._issue([])))

    def test_dispatcher_approval_on_assigned_issue_is_still_notified(self):
        comments = [self._comment()]
        issue = self._issue(comments, assignee_type="agent", assignee_id=self.OTHER)
        change = ad.collect_approval_request(issue)
        self.assertIsNotNone(change)
        self.assertEqual(change["reason"], "approval_request")
        # existing path still ignores comments not written by the assignee
        self.assertIsNone(ad.collect_for_issue(issue))

    def test_dispatcher_comment_without_mark_is_skipped(self):
        comments = [self._comment(content="已在本单提交选人建议，未指派、未启动。")]
        decision = ad.decide_approval_request(status="todo", comments=comments)
        self.assertEqual(decision["action"], "skip")
        self.assertEqual(decision["reason"], "none")
        self.assertEqual(ad.skip_reason_for_unassigned(comments), "not_assignee")

    def test_mentioned_agent_approval_is_notified(self):
        prior = self._comment(
            id="c-ask",
            author_type="member",
            author_id="6da98acd-e914-4724-ae6e-517fcfeb0947",
            created_at="2026-11-18T04:33:59Z",
            is_new=False,
            content="[@调研 · Codex](mention://agent/%s) 请为本单做首次选派。" % self.OTHER,
        )
        reply = self._comment(id="c-reply", author_id=self.OTHER)
        decision = ad.decide_approval_request(status="todo", comments=[prior, reply])
        self.assertEqual(decision["action"], "notify")
        self.assertEqual(decision["comment_id"], "c-reply")
        change = ad.collect_approval_request(self._issue([prior, reply]))
        self.assertEqual(change["event_id"], "agent_delivery:c-reply")

    def test_unmentioned_agent_approval_is_skipped(self):
        comments = [self._comment(author_id=self.OTHER)]
        decision = ad.decide_approval_request(status="todo", comments=comments)
        self.assertEqual(decision["action"], "skip")
        self.assertEqual(decision["reason"], "author_not_requested")
        self.assertIsNone(ad.collect_approval_request(self._issue(comments)))

    def test_quiet_status_skips_approval_request(self):
        comments = [self._comment()]
        decision = ad.decide_approval_request(status="done", comments=comments)
        self.assertEqual(decision["action"], "skip")
        self.assertEqual(decision["reason"], "quiet")
        self.assertIsNone(ad.collect_approval_request(self._issue(comments, status="done")))

    def test_member_approval_lookalike_is_skipped(self):
        comments = [self._comment(
            author_type="member",
            author_id="6da98acd-e914-4724-ae6e-517fcfeb0947",
        )]
        decision = ad.decide_approval_request(status="todo", comments=comments)
        self.assertEqual(decision["action"], "skip")
        self.assertEqual(decision["reason"], "member_author")

    def test_bridge_wires_approval_request(self):
        text = (ROOT / "multica-status-bridge.py").read_text(encoding="utf-8")
        self.assertIn("collect_approval_request", text)
        self.assertIn("decide_approval_request", text)
        self.assertIn("skip_reason_for_unassigned", text)
        self.assertIn("approval_request", text)


class AcceptanceResultAndDefaultSendTests(unittest.TestCase):
    BUILDER = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaa1"
    REVIEWER = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbb2"

    def _comment(self, **kw):
        row = {
            "id": "c-ready",
            "author_type": "agent",
            "author_id": self.REVIEWER,
            "created_at": "2026-11-18T11:11:00Z",
            "content": "READY\n验收通过，可以合。",
            "is_new": True,
        }
        row.update(kw)
        return row

    def _issue(self, comments, **kw):
        issue = {
            "issue_id": "01a1e9ac-0913-7422-a6a3-a1e25226e0c0",
            "identifier": "AA-31",
            "title": "验收",
            "status": "in_review",
            "assignee_type": "agent",
            "assignee_id": self.BUILDER,
            "workspace_slug": "aimaiai",
            "comments": comments,
            "runs": [],
        }
        issue.update(kw)
        return issue

    def test_reviewer_ready_on_assigned_in_review_is_notified(self):
        issue = self._issue([self._comment()])
        decision = ad.decide_acceptance_result(
            status="in_review",
            assignee_id=self.BUILDER,
            comments=issue["comments"],
        )
        self.assertEqual(decision["action"], "notify")
        self.assertEqual(decision["reason"], "acceptance_result")
        change = ad.collect_acceptance_result(issue)
        self.assertIsNotNone(change)
        self.assertEqual(change["reason"], "acceptance_result")
        self.assertEqual(change["delivery"], "send")
        self.assertEqual(change["event_id"], "agent_delivery:c-ready")
        self.assertIsNone(ad.collect_for_issue(issue))

    def test_default_policy_sends_outside_acm_lab(self):
        self.assertEqual(ad.route_policy("aimaiai"), "send")
        self.assertEqual(ad.route_policy("clipvibe"), "send")
        self.assertEqual(ad.route_policy("acm-lab"), "send")
        self.assertEqual(ad.route_policy("aimaiai", {"agent_delivery": "shadow"}), "shadow")
        self.assertEqual(ad.route_policy("aimaiai", {"agent_delivery": "off"}), "off")

    def test_example_routes_keep_elder_oasis_shadow(self):
        data = json.loads((ROOT / "routes.json").read_text(encoding="utf-8"))
        self.assertEqual(data["workspaces"]["elder-oasis"]["agent_delivery"], "shadow")
        self.assertEqual(ad.route_policy("elder-oasis", data["workspaces"]["elder-oasis"]), "shadow")
        change = ad.collect_acceptance_result(self._issue(
            [self._comment()],
            workspace_slug="elder-oasis",
        ), data["workspaces"]["elder-oasis"])
        self.assertEqual(change["delivery"], "shadow")

    def test_ready_is_a_standalone_word(self):
        self.assertTrue(ad.is_acceptance_result_text("结论：READY。"))
        self.assertFalse(ad.is_acceptance_result_text("already reviewed"))
        self.assertFalse(ad.is_acceptance_result_text("READYfoo"))
        self.assertFalse(ad.is_acceptance_result_text("ready"))

    def test_acceptance_phrases_are_notified(self):
        for phrase in ("验收通过", "复验通过", "验收未通过", "验收失败"):
            comments = [self._comment(id="c-" + phrase, content="本单" + phrase + "，详见说明。")]
            decision = ad.decide_acceptance_result(
                status="in_review", assignee_id=self.BUILDER, comments=comments
            )
            self.assertEqual(decision["action"], "notify", phrase)
            self.assertEqual(decision["comment_id"], "c-" + phrase, phrase)

    def test_mentioned_acceptance_author_without_ready_is_notified(self):
        prior = self._comment(
            id="c-ask",
            author_type="member",
            author_id="18fc579e-758b-4b00-ade6-91c42ea7e4ca",
            created_at="2026-11-18T10:00:00Z",
            is_new=False,
            content="[@测试验收 · Codex](mention://agent/%s) 请做独立验收。" % self.REVIEWER,
        )
        reply = self._comment(id="c-report", content="已看完 diff，建议按评论 3 处再改一版。")
        decision = ad.decide_acceptance_result(
            status="in_review",
            assignee_id=self.BUILDER,
            comments=[prior, reply],
        )
        self.assertEqual(decision["action"], "notify")
        self.assertEqual(decision["comment_id"], "c-report")

    def test_first_time_selection_mention_is_not_acceptance(self):
        prior = self._comment(
            id="c-ask",
            author_type="member",
            author_id="18fc579e-758b-4b00-ade6-91c42ea7e4ca",
            created_at="2026-11-18T10:00:00Z",
            is_new=False,
            content="[@调研 · Codex](mention://agent/%s) 请为本单做首次选派。" % self.REVIEWER,
        )
        reply = self._comment(id="c-report", content="建议指派 Builder · Codex。")
        decision = ad.decide_acceptance_result(
            status="todo",
            assignee_id=None,
            comments=[prior, reply],
        )
        self.assertEqual(decision["action"], "skip")
        self.assertEqual(decision["reason"], "none")

    def test_ordinary_reviewer_chatter_is_skipped(self):
        comments = [self._comment(content="我先看一下实现说明。")]
        decision = ad.decide_acceptance_result(
            status="in_review", assignee_id=self.BUILDER, comments=comments
        )
        self.assertEqual(decision, {"action": "skip", "reason": "none"})
        self.assertIsNone(ad.collect_acceptance_result(self._issue(comments)))

    def test_system_and_ack_and_member_are_skipped(self):
        system = [self._comment(comment_type="system", content="READY")]
        self.assertEqual(
            ad.decide_acceptance_result(status="in_review", assignee_id=self.BUILDER, comments=system)["reason"],
            "system",
        )
        ack = [self._comment(content="收到")]
        # pure ack is not acceptance text and was not requested
        self.assertEqual(
            ad.decide_acceptance_result(status="in_review", assignee_id=self.BUILDER, comments=ack),
            {"action": "skip", "reason": "none"},
        )
        requested_ack = [
            self._comment(
                id="c-ask",
                author_type="member",
                created_at="2026-11-18T10:00:00Z",
                is_new=False,
                content="[@测试验收](mention://agent/%s) 请做独立验收。" % self.REVIEWER,
            ),
            self._comment(id="c-ack", content="好的"),
        ]
        self.assertEqual(
            ad.decide_acceptance_result(
                status="in_review", assignee_id=self.BUILDER, comments=requested_ack
            )["reason"],
            "ack",
        )
        member = [self._comment(author_type="member", author_id="18fc579e-758b-4b00-ade6-91c42ea7e4ca")]
        self.assertEqual(
            ad.decide_acceptance_result(status="in_review", assignee_id=self.BUILDER, comments=member)["reason"],
            "member_author",
        )

    def test_assignee_ready_is_left_to_delivery_path(self):
        comments = [self._comment(author_id=self.BUILDER, content="READY")]
        decision = ad.decide_acceptance_result(
            status="in_review", assignee_id=self.BUILDER, comments=comments
        )
        self.assertEqual(decision["action"], "skip")
        self.assertEqual(decision["reason"], "assignee_own")
        self.assertIsNone(ad.collect_acceptance_result(self._issue(comments)))
        delivery = ad.decide_delivery(
            status="in_review",
            assignee_type="agent",
            assignee_id=self.BUILDER,
            comments=comments,
            runs=[],
            transitions=[],
        )
        self.assertEqual(delivery["action"], "notify")
        self.assertEqual(delivery["reason"], "assignee_comment")

    def test_unassigned_ready_is_notified(self):
        comments = [self._comment()]
        issue = self._issue(comments, assignee_type=None, assignee_id=None)
        change = ad.collect_acceptance_result(issue)
        self.assertEqual(change["reason"], "acceptance_result")
        self.assertEqual(change["delivery"], "send")

    def test_quiet_status_skips_acceptance_result(self):
        comments = [self._comment()]
        decision = ad.decide_acceptance_result(
            status="done", assignee_id=self.BUILDER, comments=comments
        )
        self.assertEqual(decision["action"], "skip")
        self.assertEqual(decision["reason"], "quiet")
        self.assertIsNone(ad.collect_acceptance_result(self._issue(comments, status="done")))

    def test_bridge_wires_acceptance_result(self):
        text = (ROOT / "multica-status-bridge.py").read_text(encoding="utf-8")
        self.assertIn("collect_acceptance_result", text)
        self.assertIn("decide_acceptance_result", text)
        self.assertIn("acceptance_result", text)


class RateLimitHandlingTests(unittest.TestCase):
    def test_netfail_classifies_rate_limit_as_network_not_parse(self):
        samples = [
            "multica --workspace-id x issue list: Too many requests. Please wait a moment and try again; if this keeps happening, reduce how frequently you call the API.",
            "HTTP 429 Too Many Requests",
            "rate limit exceeded",
            "rate_limit reached",
        ]
        for msg in samples:
            self.assertTrue(nf.is_rate_limit(msg), msg)
            self.assertEqual(nf.classify(RuntimeError(msg)), "network", msg)

        # Real parse/JSON failures still route to parse_failed
        self.assertFalse(nf.is_rate_limit("json parse: Expecting value"))
        self.assertEqual(nf.classify(json.JSONDecodeError("bad", "{", 0)), "parse")
        self.assertEqual(nf.classify(RuntimeError("json parse: Expecting value")), "parse")
        self.assertEqual(nf.classify(TypeError("issues field is not a list")), "parse")

    def test_netfail_rate_limit_streak_alerts_at_threshold_and_recovers(self):
        state = nf.empty_state()
        wid = "8ebc87ea-27f2-42c4-90f6-24a04e64d3f5"
        info = {
            "name": "ACM Lab",
            "slug": "acm-lab",
            "error": "Too many requests. Please wait a moment and try again",
        }
        # First 5 ticks stay silent (no parse_failed, no premature net_alert)
        for i in range(nf.STREAK - 1):
            evs = nf.observe(state, ok_ids=set(), netfail={wid: info}, now=NOW + timedelta(minutes=5 * i))
            self.assertEqual(evs, [])
        # 6th consecutive tick emits 1 degraded net_alert
        degraded = nf.observe(state, ok_ids=set(), netfail={wid: info}, now=NOW + timedelta(minutes=25))
        self.assertEqual(len(degraded), 1)
        self.assertEqual(degraded[0]["kind"], "net_alert")
        self.assertEqual(degraded[0]["subtype"], "degraded")
        # 7th tick recovery emits 1 recovered net_alert
        recovered = nf.observe(state, ok_ids={wid}, netfail={}, now=NOW + timedelta(minutes=30))
        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0]["subtype"], "recovered")

    def test_mc_raw_retries_on_429_with_backoff_and_succeeds(self):
        mod = load_bridge()
        mod.RATE_LIMIT_RETRIES = 2
        mod.RATE_LIMIT_BACKOFF_S = 3.0
        responses = [
            subprocess.CompletedProcess(["multica"], 1, stdout="", stderr="Too many requests. Please wait a moment"),
            subprocess.CompletedProcess(["multica"], 1, stdout="", stderr="Too many requests. Please wait a moment"),
            subprocess.CompletedProcess(["multica"], 0, stdout='{"issues": []}', stderr=""),
        ]
        sleeps = []
        orig_run = mod.subprocess.run
        orig_sleep = mod.time.sleep
        orig_uniform = mod.random.uniform
        orig_log = mod.log
        try:
            mod.subprocess.run = lambda *a, **kw: responses.pop(0)
            mod.time.sleep = lambda s: sleeps.append(s)
            mod.random.uniform = lambda a, b: 0.5
            mod.log = lambda _msg: None
            data = mod.mc("--workspace-id", "w1", "issue", "list", "--output", "json")
        finally:
            mod.subprocess.run = orig_run
            mod.time.sleep = orig_sleep
            mod.random.uniform = orig_uniform
            mod.log = orig_log
        self.assertEqual(data, {"issues": []})
        self.assertEqual(sleeps, [3.5, 9.5])

    def test_mc_does_not_retry_non_rate_limit_error(self):
        mod = load_bridge()
        mod.RATE_LIMIT_RETRIES = 2
        calls = []
        sleeps = []
        orig_run = mod.subprocess.run
        orig_sleep = mod.time.sleep
        try:
            def fake_run(*a, **kw):
                calls.append(a)
                return subprocess.CompletedProcess(["multica"], 1, stdout="", stderr="authentication failed")
            mod.subprocess.run = fake_run
            mod.time.sleep = lambda s: sleeps.append(s)
            with self.assertRaises(RuntimeError):
                mod.mc("workspace", "list", "--output", "json")
        finally:
            mod.subprocess.run = orig_run
            mod.time.sleep = orig_sleep
        self.assertEqual(len(calls), 1)
        self.assertEqual(sleeps, [])

    def test_mc_raises_rate_limit_after_exhausting_retries(self):
        mod = load_bridge()
        mod.RATE_LIMIT_RETRIES = 2
        mod.RATE_LIMIT_BACKOFF_S = 1.0
        calls = []
        sleeps = []
        orig_run = mod.subprocess.run
        orig_sleep = mod.time.sleep
        orig_uniform = mod.random.uniform
        orig_log = mod.log
        try:
            def fake_run(*a, **kw):
                calls.append(a)
                return subprocess.CompletedProcess(["multica"], 1, stdout="", stderr="Too many requests. Please wait")
            mod.subprocess.run = fake_run
            mod.time.sleep = lambda s: sleeps.append(s)
            mod.random.uniform = lambda a, b: 0.0
            mod.log = lambda _msg: None
            with self.assertRaises(RuntimeError) as ctx:
                mod.mc("workspace", "list", "--output", "json")
        finally:
            mod.subprocess.run = orig_run
            mod.time.sleep = orig_sleep
            mod.random.uniform = orig_uniform
            mod.log = orig_log
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleeps, [1.0, 3.0])
        self.assertEqual(nf.classify(ctx.exception), "network")


if __name__ == "__main__":
    unittest.main()
