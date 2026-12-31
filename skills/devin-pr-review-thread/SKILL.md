---
name: devin-pr-review-thread
description: Use when another agent harness must review a GitHub PR through the local Devin CLI, reuse one Devin session per repository, and publish actionable findings as GitHub review threads.
metadata:
  owner: agents-lab
  scope: repo
  version: "0.4.0"
---

# Devin PR Review Thread

Black-box adapter between an agent harness, local Devin CLI, and GitHub. Not a review-loop controller: invoke ONLY after the control thread records an explicit bounded decision under `references/review-round-contract.md` (`schema: pr-review-round/v1`). A new commit, fixed finding, or unresolved thread NEVER auto-triggers Devin again.

## 1. Consuming Agent Contract (Strict Black-Box)
- **Queue Submission (Sandbox)**: Run `python3 scripts/queue_client.py --repo-root <root> --pr <number> [--round N]` (`round` is a positive integer chosen by the control thread; host imposes no small cap). Handles request naming, mode `0600`, atomic write, and polling; never creates authorization.
- **Two Separate Protocols**:
  - Control-plane (`validate_review_round.py`): `schema: pr-review-round/v1` — NEVER send to worker/provider.
  - Queue request: `schema: devin-host-review/v1` with ONLY `repository_root`, `pr_number`, optional `round`, `timeout_seconds` — NEVER include `authorization` (host worker issues one-shot authorization after preflight). Example: `{"schema":"devin-host-review/v1","repository_root":"/absolute/repo","pr_number":232,"round":2,"timeout_seconds":900}`.
- **Blocking Wait**: Keep waiting on the same queue client process for the full budget (default `1800s` or equivalent; NEVER use short diagnostic timeouts like `90s`). The absence of intermediate stdout, failed terminal inspection, or early GitHub queries must not be interpreted as a provider failure. NEVER submit a replacement request, synthesize `await-user`, or record post-triage before terminal exit. Note: normalized `await-user` exits `0` with JSON on stdout.
- **Hard Prohibitions**: NEVER invoke `host_provider.py`, `preflight.py`, Devin, or `gh` directly from sandbox; NEVER read `host_worker.py`/`host_provider.py`/preflight internals; NEVER read/write/rotate/repair the session registry or `round-authorizations.json`; NEVER inspect or paste raw provider output into PR threads; NEVER fix findings, resolve threads, create a review verdict (review threads only), or request re-review.
- **On Non-`ok` Status**: Return `await-user` with top-level `failure_code` and protected `evidence_ref` (unless rejected pre-evidence, in which case `failure_code` still identifies rejection). Do NOT retry, repair, or substitute anything yourself; preserve the control-plane round decision.

## 2. Model & Failure Policy (Fail Closed)
- **Exact Free Model**: `swe-2-high / SWE-2 High` (local CLI) ONLY. Host preflight verifies live CLI catalog reports `cost_tier: Free` with no conflicting price summary (no fixed calendar expiry; see `https://docs.devin.ai/desktop/models`). Missing, paid, duplicate, or ambiguous metadata fails closed—NEVER substitute `SWE-2.1`, `Ultrafast`, `Fusion`, or a cloud session.
- **Large-PR Diff Transport Retry Boundary**: Fetch the verified patch via GitHub REST diff media type before falling back to `gh pr diff`. Retry ONLY transport-shaped failures (TLS, timeout, proxy, connection, DNS, EOF) up to **≤3 attempts per path**; **NEVER retry** authentication, identity, or HTTP errors. Exhausted transport retries surface as `github_transport_unavailable` (distinct from `pr_not_found_or_forbidden` and `github_response_invalid`).
- **Structured Failure Codes**:
  - `github_transport_unavailable` (proxy/TLS/DNS/timeout/connection/EOF transport failure)
  - `pr_not_found_or_forbidden` (non-transport `gh` identity/access failure)
  - `github_response_invalid` (malformed GitHub output)
  - `repository_boundary_mismatch` (resolved Git common dir differs from enrolled repo; rejects same-origin independent clones)
  - `session_working_directory_drift` (fixed Devin session observed at another workspace)
  - `preflight_timeout` (host preflight 90s ceiling; per-invocation Devin `list` 30s sequential budget)
- **Publication Rule**: Provider success ≠ GitHub acceptance; publish only validated findings as review threads, then hand off to round control. Run `scripts/validate_review.py --help` before publishing and `scripts/validate_review_round.py --help` before recording the round.

## 3. Host Maintainer Operations (Not Consuming-Agent Steps)
- **Registry & Enrollment**: v2 registry is non-secret metadata keyed by normalized `owner/repository`. Migrate legacy root-keyed entries once via `python3 scripts/migrate_session_registry.py` (mode-0600 backup, atomic rewrite). Enroll via `python3 scripts/host_setup.py --repo-root <main-root> --worktree-parent <parent> --session-id <id>`; if Devin session cwd is the repo's immediate parent, pass `--session-root <parent> --session-layout parent-of-repository` (explicit, never inferred; worktree parent must be under session root; binds via Git common dir, never sibling repos). Underlying primitives: `host_enroll.py`, `session_enroll.py`. Preflight uses DB workspace hint + sequential worktree scan (`discovery_strategy: db-hinted-sequential-worktrees-v2`, 30s per-candidate `list` budget, 90s preflight ceiling) and always resumes Devin from registered main workspace; large patches use mode-0600 `--prompt-file` (never argv).
- **Proxy, Preflight & LaunchAgent**: Export `https_proxy`, `http_proxy`, `all_proxy` before invoking Python (`exec` alone does not export). Diagnostics: `python3 scripts/preflight.py --repo-root <root> --pr <number>` or `host_worker.py --startup-check --repo-root <root> --pr <number> --check-only` (prints `status=ready` and exits; omitting `--check-only` leaves `host_worker.py` serving the queue and racing the login service—single-consumer queue). macOS service: `python3 scripts/install_launchd_service.py` (`RunAtLoad`/`KeepAlive`, preserves host proxy env, points at canonical skill path, no hard-coded PR); verify via `launchctl print gui/$UID/com.tr.agentslab.devin-pr-review-thread` + `--check-only` preflight. After script updates, restart the worker from the **canonical skill path** (verify `discovery_strategy: db-hinted-sequential-worktrees-v2` to rule out stale worker copies).
- **Cleanup**: `python3 scripts/cleanup.py` (dry-run; preserves current/referenced evidence & unexpired authorizations). Deletion requires `--apply`; expired unused authorizations require `--expire-unused-authorizations`.
- **References**: `references/review-round-contract.md` (required before loop), plus maintainer-only `references/runtime-recovery.md` and `references/protocol.md`.
