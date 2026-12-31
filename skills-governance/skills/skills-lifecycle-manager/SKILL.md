---
name: skills-lifecycle-manager
description: Find candidate skills, compare build-vs-install options, run security-aware preinstall checks, and decide whether an existing local, third-party, or new skill path is the best fit.
metadata:
  owner: agents-lab
  scope: repo
---

# Skills Lifecycle Manager

General user-facing pre-action decision gate for skill discovery, build-vs-install comparison, lightweight security screening, and routing to specialized governance workflows.

## 1. Boundaries & Routing
- **Use for**: use `skills-lifecycle-manager` when the first question is "should we reuse, install, fork, or build"; use `skills-governance-audit` when the first question is "what is going on in this skill set".
- **Out of Scope by Default**: Do NOT run whole-repo conflict audits, Skills CLI takeovers, canonical local intakes, global-promotion gates, or automatic updates to repo-specific inventory, backlog, or conventions docs (may recommend caller/another workflow update them, never a built-in step).
- **Route Explicitly When Exposed**:
  - Unclear ownership, overlap/conflict scan, or runtime/plugin provider/version review → `skills-governance-audit`
  - Third-party local copy returning to `npx skills` ownership → `skills-cli-reconcile`
  - Self-authored local skill entering canonical Git source → `skills-intake-local`
  - Locally owned skill evaluated for global scope → `skills-promote-global`

## 2. Decision Workflow
1. **Clarify Need**: Required capability, one-off vs repeatable skill, and whether local ownership is needed.
2. **Search Order (Prefer Reuse Before Build)**: (1) already-owned local skills → (2) user-global skills → (3) third-party install candidates → (4) runtime-bundled and enabled-plugin candidates.
3. **Assess Fit**: Task coverage, repo/vault/machine coupling, narrowness/reliability, and adaptation cost.
4. **Lightweight Security Screening** (screening, not full audit): Note network/secret-handling behavior, external scripts/binaries, heavy/suspicious footprint, and installer risk signals before recommending install or fork.
5. **Upgrade Safety**: Require baseline + before/after diff review for non-local candidates when supported; if a diff cannot be produced, state that limitation explicitly and lower confidence in automatic updates.
6. **Choose Path**:
   - `reuse_local`: owned skill fits with minor/no adaptation
   - `install_third_party`: candidate fits and local ownership not required
   - `fork_then_adapt`: close third-party candidate needs stable local changes
   - `build_new`: no suitable option exists
   - `route_to_governance_workflow`: real next step is audit, takeover, intake, or promotion review

## 3. Required Output Contract
Input: `task_or_domain` (plus optional project, known candidates, constraints). Always report:
- `task_or_domain`, `candidate_sources`, `existing_fit_assessment`, `security_screening_summary`
- `source_classification`: `local_custom` | `runtime_builtin` | `runtime_plugin` | `skills_cli_managed` | `third_party_unmanaged` | `third_party_customized` | `unknown`
- `update_authority`: `git` | `runtime` | `plugin` | `skills CLI` | `explicit review` | `unknown`
- `customization_options`: `none` | `wrapper` | `overlay` | `fork` | `policy exclusion` | `local replacement` (details & order live in `../docs/customization.md`; record choice only)
- `baseline_and_diff_requirement`: `required` | `reviewed` | `unavailable with limitation`
- `recommended_path`: `reuse_local` | `install_third_party` | `fork_then_adapt` | `build_new` | `route_to_governance_workflow`
- `why_not_the_other_paths`, `followups`. (Example: `examples/reuse-vs-install-skill.md`.)
