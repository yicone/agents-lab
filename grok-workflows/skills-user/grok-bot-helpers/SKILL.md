---
name: grok-bot-helpers
description: >-
  use when any Grok Bot needs local macOS harness helpers (cursor-agent
  forensics/mechanical, or Codex CLI + Astra or Terra Computer Use) for work
  that Multica workspace agents cannot cover
---
# Grok Bot helpers

Shared local harness helpers for **any** of the user's Grok Bots. Not Multica Squad. Not limited to one Mac: run on whichever **registered macOS** machine fits the task (`ListMachines` → Shell `machineId`). Require `cursor-agent` and/or `codex` on that Mac's PATH.

## Members

| Code | Binary | Default | Use for |
| --- | --- | --- | --- |
| `forensics` | `cursor-agent` | `grok-4.7-medium` + `--mode ask` | Read-only forensics, classify, summarize |
| `mech` | `cursor-agent` | `grok-4.7-medium` (writable) | Batch mechanical writes under **this bot's** run dir |
| `cu` | `codex exec` | `gpt-6-astra` + Computer Use | Browser / GUI / Computer Use; also modeling GUIs (Fusion 360, Blender, OpenSCAD) |
| `cu-terra` | `codex exec` | `gpt-6.1-terra` + Computer Use | Browser / GUI / Computer Use; newest model with strong Computer Use. Real click/screenshot path not yet verified (smoke test 2026-10-27 was read-only) |

Optional backup: `grok` CLI. Do not enable `acpx` unless the owner says so.

Quota: no per-bot caps unless the owner adds governance later. Prefer `forensics` when read-only is enough (Cursor own Grok).

## Report which helper (required)

Whenever you **dispatch or start** any member of this helper squad, tell the user **in the same turn** which one it is—before or as the work starts, not only in the final report. Do the same if you switch helpers mid-task (e.g. `cu` failed → retry `cu-terra`).

Say it in plain words with the **Code** from the table above (and the machine label when known). Examples:

- `已派本地助手小队 mech（cursor-agent / grok-4.7-medium）在 tr-mini-m4 落盘脚本。`
- `改派 cu-terra（codex / gpt-6.1-terra + Computer Use）继续点选。`

Do **not** bury the code only inside a log path or subagent title. Grok Bot internal executor/computerUse subagents are not this squad—only name them if the user asked about internals; for helper-squad work, always name `forensics` / `mech` / `cu` / `cu-terra`.

## Directories

On the Mac you target:

- Scripts: `~/multica-handoff/helpers/`
- Per-bot workspace: `~/multica-handoff/helpers/runs/<bot-slug>/…`
- `<bot-slug>`: stable short name for the calling bot (e.g. `agent-steward`, `multica-forward`). Create the dir if missing.

Legacy path `~/multica-handoff/steward/helpers/` is a pointer only.

## Hard rules

1. **Research/调研** stays on Multica issues + research agents. Helpers never write research bodies.
2. Writable trust defaults to that bot's `runs/<bot-slug>/` tree only. Do not `--trust` / writable-sandbox user code repos unless the owner explicitly widened scope for that task.
3. **Publish actions** (push, open PR, merge, deploy, production changes): see below.
4. Credentials: never print tokens; never store PATs in chat or memory.
5. **Echo the helper Code** on every dispatch/switch (see “Report which helper”).

## How to run

```bash
~/multica-handoff/helpers/run-forensics.sh <bot-slug> <workdir> <prompt-file>
~/multica-handoff/helpers/run-mech.sh <bot-slug> <workdir> <prompt-file>
~/multica-handoff/helpers/run-cu.sh <bot-slug> <workdir> <prompt-file>
~/multica-handoff/helpers/run-cu-terra.sh <bot-slug> <workdir> <prompt-file>
```

`workdir` may be a name under the bot run root, or an absolute path still inside that root. Always write a self-contained UTF-8 prompt file first. Tee goes to `agent.stdout.log` in the workdir.

### Inline

```bash
cursor-agent -p --trust --model grok-4.7-medium --mode ask --output-format text "$(cat PROMPT.md)"
# mech: drop --mode ask; cwd under the bot run dir
codex exec -m gpt-6-astra -s workspace-write --skip-git-repo-check -C "$WD" --enable computer_use "$(cat PROMPT.md)"
# cu-terra: same, with -m gpt-6.1-terra (check `codex debug models` live; the local models cache can lag)
```

## Publish actions (push / merge / deploy)

**Default:** prepare-only — gather evidence, draft commit messages, prepare patches under the bot run dir, draft PR text. Do not push, open/merge PRs, or deploy on your own initiative.

**Allowed exceptions** (owner standing rule, 2026-10-26):

1. **This-turn named approval** — the owner in this chat named the exact issue + action + SHA (or branch HEAD they just accepted) for that publish step.
2. **Approved Multica task worktree** — the action is inside an existing Multica issue task worktree whose implementation issue already carries a recorded owner approval for that same action (push / PR / merge / deploy as named). Verify issue, branch, approved SHA, clean tree, and existing PRs first; never invent a new approval from a plan-only comment.

Outside these two, stay prepare-only. Revocation by the owner applies immediately.

## Routing

- Pure read / classify → `forensics`
- Files only under this bot's run dir → `mech`
- **Web pages on the user's Mac** (reading or operating a site, including logged-in ones): first load the global skill 「浏览器与桌面操作选型」 (skill-1796181708073) and follow it. Default is the `ego-browser` CLI run from a host shell (`forensics` / `mech` or the bot's own machine Shell), not Computer Use. Use `cu` / `cu-terra` for web pages only as the fallback that skill names (e.g. a page that only works through real clicks in the visible ego lite window), and only when someone can approve Computer Use for ego lite or it is already allowed.
- Needs clicking in a non-browser local GUI / Computer Use → `cu` (Astra) or `cu-terra`; a bot's own description may name a preference (the 3D 打印 Bot prefers `cu-terra` for computer operation and `cu` for modeling software such as Fusion 360, Blender, OpenSCAD). If one fails, try the other. For other accessibility-tree desktop automation, see the selection skill (agent-desktop).
- Multica product work, task worktrees, 调研 → Multica agent via issue
