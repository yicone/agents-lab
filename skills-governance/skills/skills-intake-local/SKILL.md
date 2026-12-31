---
name: skills-intake-local
description: Intake a locally owned skill into the canonical skills repository by confirming ownership, normalizing structure, choosing the right scope, creating adapter links, and recording the result.
metadata:
  owner: agents-lab
  scope: repo
---

# Skills Intake Local

Intake **locally owned** skills into the canonical Git repo (default: `~/Workspace/agents-lab/skills/<skill-name>/`) for single-skill intake or batch/directory normalization.

## 1. Scope & Hard Stop Boundaries
- **Locally owned ONLY**: Never copy third-party skills into the canonical repo, never promote to global without a separate generalization pass, never resolve deep multi-skill conflicts.
- **Routing**: Third-party provenance → STOP and route to `skills-cli-reconcile`; explicit global promotion evaluation → `skills-promote-global`.
- **Auto vs Stop**: Safe to proceed when self-authorship, canonical repo, and adapter destination are clear with no third-party ambiguity. **Hard stop** when: confirmed third-party provenance exists, canonical destination is unknown, local-vs-upstream ambiguity exists, global promotion is requested without generalization, or adapter target could affect another unconfirmed environment.

## 2. Workflow
1. **Confirm Ownership**: Verify self-authorship / repo-or-vault coupling / no reliable third-party provenance. If a runtime-facing directory was mistakenly used as source of truth, set `case_classification: runtime_adapter_normalization`.
2. **Decide Scope**: `repo_scoped` (this repo's workflow/namespace) | `target_scoped` (maintained here, adapted only to an external project/vault) | `candidate_global` (reusable only after separate generalization). Reuse in two places is NOT proof for immediate global promotion.
3. **Normalize Canonical Source**: Place under `<skills-canonical-repo>/skills/<skill-name>/`; keep `SKILL.md` + needed supporting folders (references/scripts/examples/prompts/assets); remove accidental clutter; add frontmatter metadata (`owner`, `scope`, `adapter_targets`, optional `version`) only when useful.
4. **Separate Source vs Adapter**: NEVER keep real source in `.agents/skills/`, `.codex/skills/`, `~/.agents/skills/`, or external target project skill dirs—those are runtime-facing symlink/exposure adapters only. Apply consistently across batch members (repo symlink, runtime-specific `.codex/skills/` symlink, target-only symlink, or none).
5. **State Tracking & Conventions Docs**:
   - Default inventory (when applicable): `skills-governance/config/skills-inventory.json` (validate via `skills-governance/scripts/validate_skills_inventory.py --check-paths`).
   - `[[OS-LOG/Skills 当前状态清单]]` is a one-way human mirror from JSON. **NEVER** write live inventory state into `[[OS-RES/Skills 管理与治理原则]]`.
   - Update durable conventions docs when intake changes repo rules/layout: `skills-governance/docs/skills.md`, `skills-governance/docs/skills-versioning.md`, or related indexes/checklists.
6. **Follow-ups**: Flag rename/conflict risk, machine-specific path coupling, future global-promotion candidacy, or missing tests/examples.

## 3. Required Output Contract
Always report (inputs: `skill_name`, `skill_path`, plus optional target/batch context):
- `case_classification`: `single_skill_intake` | `runtime_adapter_normalization` | `batch_local_intake`
- `shared_trigger`
- `skill`
- `ownership_classification`: `local_custom` | `local_custom_generalizable` | `not_local_stop`
- `scope_decision`: `repo_scoped` | `target_scoped` | `candidate_global`
- `provenance` (`local` | `mixed` | `unknown`), `canonical_source_path`, `current_install_shape` (`real directory` | `symlink` | `mixed`), `adapter_strategy` (`repo` | `target` | `runtime-specific` | `none`), `risk_summary`, `changes_made`, `followups`.
- **Batch/directory cases** MUST use two-layer output and also report: `batch_members`, `verification_result`, `per_skill_records`. (Example: `examples/runtime-adapter-normalization.md`.)
