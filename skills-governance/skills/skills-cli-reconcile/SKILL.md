---
name: skills-cli-reconcile
description: Reconcile an existing third-party skill back under Skills CLI management by confirming provenance, classifying the local copy, reinstalling from upstream when safe, and recording risk and follow-up notes.
metadata:
  owner: agents-lab
  scope: repo
---

# Skills CLI Reconcile

Bring an existing **third-party** skill back under `npx skills` management.

## 1. Scope & Hard Stop Boundaries
- **Third-party ONLY**: Never intake local skills into canonical Git, never promote to global, never rewrite skill content, never resolve deep multi-skill conflicts.
- **Related Routing**: Locally owned → STOP and route to `skills-intake-local`; global reuse evaluation → `skills-promote-global`; unclear source class/local delta/conflict → `skills-governance-audit` first.
- **Hard Stop Conditions** (do NOT reinstall/overwrite):
  - Evidence of local ownership (already in canonical `skills/`, user-authored, prior local classification, or tightly coupled to repo/vault workflow)
  - Local delta detected (`third_party_customized` / `local_delta_detected`) without explicit user authorization for replacement/fork
  - Only available action would destroy meaningful local edits
  - Provenance remains ambiguous after checks (`third_party_unknown_upstream`)
  - High risk with unclear necessity, or overwrite not authorized

## 2. Workflow
1. **Confirm Not Locally Owned**: Stop and route to `skills-intake-local` if locally owned.
2. **Inspect Shape**: Real directory vs symlink; confirm `.claude/skills/` or `.codex/skills/` are exposure layers only; check scripts/assets/deps affecting reinstall safety.
3. **Confirm Provenance (Strict Order)**: (1) user-provided → (2) existing state note/registry/inventory → (3) `npx skills find <skill_name>` → (4) known GitHub repo URL → (5) content comparison with upstream `SKILL.md`. If still unconfirmed: classify `third_party_unknown_upstream`, do NOT reinstall, ask user for source confirmation.
4. **Classify & Preserve Baseline**: Determine if already CLI-managed, outdated, modified, or source-confirmed unmanaged. Before any overwrite, preserve a baseline and produce a human-reviewable diff when possible. If local edits exist, classify `third_party_customized` (`local_delta_detected`) and STOP unless user authorizes replacement/fork.
5. **Reinstall When Safe**: Prefer `npx skills add owner/repo@skill`; if `find` does not expose it but repo is known, use `npx skills add <repo-url> --skill <skill_name>`. Post-install: verify Skills CLI ownership, exposure symlinks intact, and post-install copy matches reviewed candidate.
6. **Preserve Risk Signals**: Record `skills CLI` summary—specifically **Gen risk**, **Socket alerts**, and **Snyk risk** (successful install never substitutes for risk review).
7. **State Tracking**: When inventory exists, update `skills-governance/config/skills-inventory.json` (validate via `skills-governance/scripts/validate_skills_inventory.py --check-paths`). `[[OS-LOG/Skills 当前状态清单]]` is a one-way human mirror from JSON; **NEVER** write live state into `[[OS-RES/Skills 管理与治理原则]]`.

## 3. Required Output Contract
Inputs: `skill_name`, `skill_path` (plus optional provenance/baseline/overwrite permission). Always report:
- `skill`, `provenance` (`owner/repo@skill` | `unknown`)
- `classification`: `third_party_cli_managed` | `third_party_outdated_copy` | `third_party_modified` (`third_party_customized`) | `third_party_unknown_upstream`
- `scope`: `third_party` | `third_party_target_scoped`
- `current_install_shape`: `real directory` | `symlink` | `mixed`
- `baseline_reference`, `diff_summary`, `customization_status` (`none_detected` | `local_delta_detected` | `unknown`)
- `action_taken` (`none` | `CLI reinstalled` | `marked unknown` | `skipped`), `risk_summary` (Gen/Socket/Snyk), `required_changes`, `followups`. (Example: `examples/minimal-cli-reconcile.md`.)
