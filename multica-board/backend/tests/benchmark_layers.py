"""Reproducible offline layers benchmark; stdlib, synthetic temporary DBs only.

Run: python3 tests/benchmark_layers.py --output result.json
Never accepts an existing database path or makes network/CLI calls.
"""

import argparse
import faulthandler
import json
import platform
import sqlite3
import statistics
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multica_board.store import Store
from multica_board.views import Views
from test_layers_query import STATUS_SQL, populate_layers

INDEX = "CREATE INDEX changes_server_workspace_kind ON changes(server,workspace_id,kind)"


def samples(store, *, cold):
    elapsed = []
    rows = None
    for _ in range(5):
        if cold:
            store.query("PRAGMA shrink_memory")
        start = time.perf_counter()
        rows = store.query(STATUS_SQL, ("s", "w"))
        elapsed.append((time.perf_counter() - start) * 1000)
    return {"samples_ms": elapsed, "median_ms": statistics.median(elapsed), "max_ms": max(elapsed)}, rows


def concurrent_reads(store):
    view = Views(store, "s", app_url="https://app.test", collect_interval_s=60)
    expected = view.layers()
    barrier = threading.Barrier(2, timeout=5)

    def layers():
        barrier.wait()
        for _ in range(40):
            assert view.layers() == expected
        return 40

    def other():
        barrier.wait()
        for _ in range(40):
            assert store.query("SELECT COUNT(*) AS n FROM issues WHERE server=?", ("s",)) == [{"n": 5}]
        return 40

    start = time.perf_counter()
    # A timed-out executor normally still joins stuck threads on exit. This
    # process watchdog makes five seconds a real upper bound even on deadlock.
    faulthandler.dump_traceback_later(5, exit=True)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(layers), pool.submit(other)]
            _, pending = wait(futures, timeout=5)
            assert not pending, "isolated concurrent reads exceeded 5 seconds"
            counts = [future.result() for future in futures]
    finally:
        faulthandler.cancel_dump_traceback_later()
    return {"timeout_s": 5, "elapsed_s": time.perf_counter() - start, "completed_reads": counts}


def measure(size, directory):
    store = Store(Path(directory) / f"synthetic-{size}.sqlite")
    try:
        # This Store began as a fresh current DB. Remove only the new index in
        # our disposable fixture to reproduce the actual original access path.
        with store.tx() as conn:
            conn.execute("DROP INDEX changes_server_workspace_kind")
        populate_layers(store)
        with store.tx() as conn:
            conn.executemany(
                "INSERT INTO changes(server,workspace_id,at,kind,resource_id,payload_json) "
                "VALUES('s','w','2026-12-01T00:00:00Z',?,?,?)",
                (("run" if n % 2 else "run_failed", f"synthetic-{n}", '{"status":"failed"}')
                 for n in range(size)),
            )
        before_plan = store.query("EXPLAIN QUERY PLAN " + STATUS_SQL, ("s", "w"))
        view = Views(store, "s", app_url="https://app.test", collect_interval_s=60)
        before_layers = view.layers()
        before_cold, before_rows = samples(store, cold=True)
        before_warm, _ = samples(store, cold=False)
        start = time.perf_counter()
        with store.tx() as conn:
            conn.execute(INDEX)
        index_seconds = time.perf_counter() - start
        after_plan = store.query("EXPLAIN QUERY PLAN " + STATUS_SQL, ("s", "w"))
        assert "server=? AND workspace_id=? AND kind=?" in after_plan[0]["detail"]
        after_cold, after_rows = samples(store, cold=True)
        after_warm, _ = samples(store, cold=False)
        assert before_rows == after_rows, "raw row sequence changed"
        assert before_layers == view.layers(), "layers response changed"
        ratio = {condition: after["median_ms"] / before["median_ms"]
                 for condition, before, after in (("cold", before_cold, after_cold),
                                                  ("warm", before_warm, after_warm))}
        result = {
            "interfering_rows": size, "target_rows": len(after_rows),
            "before_plan": before_plan, "after_plan": after_plan,
            "before": {"cold": before_cold, "warm": before_warm},
            "after": {"cold": after_cold, "warm": after_warm},
            "after_before_median_ratio": ratio, "fivefold_target_met": all(r <= .2 for r in ratio.values()),
            "index_build_s": index_seconds, "correctness": "raw rows and full layers identical",
            "concurrency": concurrent_reads(store),
        }
        return result
    finally:
        store.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="atlas-layers-synthetic-") as tmp:
        result = {
            "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
            "platform": platform.platform(), "clock": "time.perf_counter",
            "conditions": {"cold": "PRAGMA shrink_memory before each sample; SQLite page cache cold, OS cache uncontrolled/warm",
                           "warm": "same connection, immediately after cold samples; no OS cache flush"},
            "samples_per_condition": 5,
            "fixtures": [measure(size, tmp) for size in (100_000, 1_000_000)],
        }
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0 if all(f["fivefold_target_met"] for f in result["fixtures"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
