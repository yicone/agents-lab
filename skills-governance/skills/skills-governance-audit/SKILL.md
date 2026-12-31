---
name: skills-governance-audit
description: Use when scanning a project, vault, or skill directory for ownership drift, provenance gaps, conflict signals, naming-taxonomy inconsistencies, or unclear routing between existing skills. Also use when measuring a skill's static token footprint or file size against its context budget.
metadata:
  owner: agents-lab
  scope: repo
---

# Skills Governance Audit

## 1. Scope & Read-Only Boundary
- Strictly **read-only scanner**: never intake, reinstall, rename, move, rewrite, or promote any skill during the audit.
- Route follow-up mutations to dedicated workflows (do not execute them here):
  - `skills-intake-local`: canonical intake of locally authored skills (`local_custom`).
  - `skills-cli-reconcile`: third-party CLI reconciliation—primary route for BOTH `third_party_unmanaged` AND `third_party_customized` (including `modified` third-party skills with local edits; warn explicitly to preserve local customizations rather than blind overwrite; do NOT divert `third_party_customized` to `skills-lifecycle-manager`).
  - `skills-promote-global`: global promotion evaluation.
  - `skills-lifecycle-manager` for reuse/install/fork/build decisions across source classes.
  - `runtime/plugin review` or `manual clarification only`: when ownership/intent is unresolved.

## 2. Scripted Evidence Bundle Contract (Run Before Judging)
Run the read-only audit scripts (`skills-governance/scripts/drift_report.py`, `skills-governance/scripts/capability_contract.py`, `skills-governance/scripts/token_footprint.py`, `skills-governance/scripts/conflict_report.py` with `--format text` or `--format json`) before judging, or cite supplied read-only script outputs directly:
- Trust script outputs for `bytes_div_4` (`ceil(utf-8 bytes / 4)`) token math, drift statuses (`missing|modified|stale|unverified|aligned`), conflict types, and `--check` exit code `2` gates. Do not hand-invent metrics or ignore script output.
- If a runtime/binary (e.g., SkilLock) is missing or mismatched, report `unmeasured` with fallback reason; never fabricate coverage.

## 3. Durable Judgment Rules (What Scripts Cannot Decide)
1. **Provenance vs Visibility**: Runtime visibility or a matching directory/lock name is NOT provenance. Classify source authority (`local_custom`, `runtime_builtin`, `runtime_plugin`, `skills_cli_managed`, `third_party_unmanaged`, `third_party_customized`, `unknown`) separately from visible adapter paths; unrecorded installs are `missing` / provenance `unverified`.
2. **Capability & High-Risk Hard Stop**: If a skill has undeclared behavior exceeding `capabilities` or is `high_risk` without `review_time` and neither `quarantined` nor `policy_exclusion`, `--promote <name> --check` blocks (exit 2). **Hard stop**: hold at `quarantined` or `policy_exclusion` (never invent a new isolation state) and block promotion.
3. **Token Budget Gate**: Eager `SKILL.md` > 5,000 static tokens triggers `token_over_budget` at every scope. Recommend `references_subdirectory` (move supporting text to `references/` for on-demand load) and block global promotion—do NOT rewrite the skill inside the audit. Referenced docs are quantified (`referenced_tokens`, `linked` flag) for visibility only and never gate the skill.
4. **Conflict Precedence vs Stop-and-Ask**: Apply `routing-precedence`: specific context wins (`target adapter > project > canonical local > runtime plugin > runtime builtin > global`). **Stop-and-Ask** (never pick by runtime load order or `SCOPE_RANK`) for: same-layer overlap, `behavior_divergence`, unresolved `name_collision`, `dependency_conflict`, `trigger_ambiguity` without a boundary fact, or any `unknown` source. Keep `responsibility_overlap` and `trigger_ambiguity` distinct.
5. **Naming Coherence**: Do not reflexively penalize mixed prefixes. When prefix families reflect deliberate architectural layers (e.g. user workflow vs policy helper vs transport), classify as `taxonomy_mixed_but_explained`; reserve `naming_taxonomy_drift` / `rename_candidate` for unexplained inconsistency.

## 4. Authoritative State Destinations (Cite ONLY When Relevant)
Only cite these default canonical governance destinations when the task asks for state-update destinations, inventory persistence, or vault/backlog mapping (do **not** inject unrequested external paths/tickets into isolated fixture-only audits):
- Live inventory JSON: `skills-governance/config/skills-inventory.json`; validate with `skills-governance/scripts/validate_skills_inventory.py --check-paths`.
- Backlog status: Multica `ACM-122` (and `[[OS-LOG/Skills 治理待办与未决事项]]` for human backlog notes only while that page remains in use).
- Human mirror: `[[OS-LOG/Skills 当前状态清单]]` (projected one way from JSON).
- **Forbidden live-state target**: never write live inventory or backlog state into `[[OS-RES/Skills 管理与治理原则]]`.

## 5. Minimum Report Output & Examples
Present: `Audit Scope`, `Scope Summary`, `Source Classifications & Authority`, `Drift / Capability / Token Footprint` (citing script results and gates), `Conflict Findings` (type, skills, impact, winner/boundary or `stop-and-ask`), `Naming Findings`, `Routing Recommendations`, `State Update Suggestions` (strictly grounded in scope), and `Follow-up`.

Reference examples (on-demand only): `examples/repo-scan-with-conflicts.md`, `examples/token-footprint.md`, `examples/capability-contract.md`.
