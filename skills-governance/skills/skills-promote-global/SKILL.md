---
name: skills-promote-global
description: Evaluate whether a locally owned or project-scoped skill should be promoted to global scope by checking coupling, naming, conflict risk, and generalization readiness before any install or move is performed.
metadata:
  owner: agents-lab
  scope: repo
---

# Skills Promote Global

**Generalization gate** (not a blind move/install) when a user explicitly asks to promote a locally owned or project/target-scoped skill to global scope.

## 1. Boundaries & Hard Stop Conditions
- **Not For**: First-time canonical local intake (→ `skills-intake-local`), third-party `skills CLI` takeover (→ `skills-cli-reconcile`), deep post-promotion dependency conflicts, or unreviewed global copy.
- **Insufficient Reasons**: NEVER promote merely because a skill was useful twice, for convenience, or to avoid maintaining two versions.
- **Auto vs Stop**: Safe to output a recommendation automatically. Do NOT perform actual promotion automatically when coupling is high, naming risk exists, a same-name skill exists, or cross-project behavior would diverge.
- **Hard Stop Conditions**:
  - Skill is actually third-party (route to `skills-cli-reconcile`)
  - Name collides with an existing important global skill or creates unresolved cross-project ambiguity
  - `python3 skills-governance/scripts/capability_contract.py --promote <skill_name> --check` exits `2` (DO NOT promote)
  - High-risk capability gate: any skill declaring `capabilities.network`, `capabilities.secrets`, `capabilities.filesystem: write`, or the equivalent SkilLock behavior map with no `review_time` MUST stay `quarantined` or `policy_exclusion` — neither state is globally installable (declaration spec: `skills-governance/docs/capability-declaration.md`)

## 2. Evaluation & Promotion Gate
1. **Confirm Promotion Intent**: Stop and route if user only wants local intake (`skills-intake-local`) or third-party reinstall (`skills-cli-reconcile`).
2. **Inspect Coupling**: Explicitly list repo-only paths, vault-only paths, machine-specific absolute paths, project page names/namespaces/process assumptions, and user-specific env vars or secrets layout.
3. **Evaluate Naming & Conflict Risk**: Flag names that are too project-specific, too generic, misleading outside original context, or colliding with existing global/marketplace/local skills (or shadowing project-scoped behavior).
4. **Decide Promotion Path**:
   - `promote_now`: low coupling, safe name, low conflict risk
   - `generalize_first`: reusable but still has local assumptions
   - `rename_then_promote`: main blocker is naming ambiguity/collision
   - `keep_local`: tightly bound to one repo, vault, or machine
5. **Define Smallest Required Changes**: Remove hard-coded paths, parameterize local page names, split local vs global versions, rename, or isolate secrets/env deps.
6. **Mandatory Pre-Install Capability Gate (Before Any Global Install)**:
   - Run `python3 skills-governance/scripts/capability_contract.py --promote <skill_name> --check`.
   - On exit `2`, hard-stop promotion, cite `skills-governance/docs/capability-declaration.md`, and keep the skill in `quarantined` or `policy_exclusion` until capabilities (`capabilities.network`, `capabilities.secrets`, `capabilities.filesystem: write`, or SkilLock behavior map) are reviewed and `review_time` is recorded.
7. **State Tracking**: When applicable, update `skills-governance/config/skills-inventory.json` (validate via `skills-governance/scripts/validate_skills_inventory.py --check-paths`). `[[OS-LOG/Skills 当前状态清单]]` is a one-way human mirror from JSON; **NEVER** write live state into `[[OS-RES/Skills 管理与治理原则]]`.

## 3. Required Output Contract
Inputs: `skill_name`, `skill_path` (plus optional scope/target/reason/consumers). Always report:
- `skill`, `promotion_decision` (`promote_now` | `generalize_first` | `rename_then_promote` | `keep_local`)
- `provenance` (`local` | `mixed` | `unknown`), `current_scope` (`repo_scoped` | `target_scoped` | `candidate_global`)
- `coupling_findings`, `naming_risk` (`low` | `medium` | `high`), `conflict_risk` (`low` | `medium` | `high`)
- `risk_summary` (`coupling` | `naming` | `conflict` | `mixed`), `required_changes`, `recommended_next_step`. (Example: `examples/keep-local-acns-pdf-summary.md`.)
