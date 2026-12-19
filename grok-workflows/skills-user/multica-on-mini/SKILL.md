---
name: Multica on mini
description: >-
  use this when operating Multica via CLI or App—issues, comments, statuses,
  agents, workspaces, daemon, worktrees, or “through Multica” (API ops run on
  the shared Linux box first; daemon/worktrees/Board on tr-mini-m4)
---
# Multica on mini (and shared Linux box)

Operate Multica via the CLI. Do not invent a Multica connector.

## Who does what (read first)

- Product/PM bots: only their own workspace's issues — read results, file requests, convey approvals. Do not touch infrastructure.
- **已定执行人的批准传达**（用户在该 PM 聊天里按单号+动作（+SHA）批准，且执行人已定：作者 push/开 PR、Steward 合并治理类纯文档 PR、DevOps 合并代码或需部署的 PR / 部署、或答复当前指派人）：治理类纯文档 PR 的合并由 PM 转告 Agent Steward（Steward 在 Mini 上用 gh 直接合并，不经 Multica @唤醒、不新建合并单、不派 DevOps）；其余由 **PM bot 在目标实现单上直连传达**（见下方「Direct Approval Relay」），不经副调度、不经 Steward。
- Agent Steward owns cross-workspace work and infrastructure: daemon, status bridge, dispatch sidecar, Board/Atlas service, agent/runtime config, and this skill.
- ACM Lab **首次选派**、初审与**独立验收编排**（验收人 ≠ 实现人、未 push worktree/bundle 门槛）、以及 **ACM-487 / Wakeup 超时巡检**仍由 Multica agent 副调度执行。已有目标实现单时，向副调度发首次选派或独立验收请求：在该目标单上评论并 `[@副调度](mention://agent/9bfe8713-ce7e-499b-830e-423223a64480)`；不要写在 ACM-487 上。副调度的选人建议和「需要你做：批准…」也写在同一张目标单上，以便状态桥通知所属 PM。若 PM 已在目标单写过批准并唤醒执行人，副调度不得重复评论或再唤醒。
- If you are not Steward and need infrastructure changed, ask Steward instead of doing it.

## Where to run the CLI

### Prefer the shared Linux box for API / control-plane ops

For pure Multica API work — `issue` / `project` / `agent` / `workspace` / `user` (query, status change, comment, assign, agent field updates) — run `multica` **directly on the shared Linux box** (omit `machineId`):

- Binary: `/home/box/.local/bin/multica` (also on `$PATH` as `multica` when installed).
- Profile: the bot's own `--profile <bot-profile>`, pinned to that bot's Multica login and default workspace. **Live box profiles today:**
  - Agent Steward → `--profile agent-steward` (`yadhiel+agent-steward@mail.grokbot.com`, default workspace ACM Lab `8ebc87ea-27f2-42c4-90f6-24a04e64d3f5`)
  - Atlas PM → `--profile atlas-pm` (`yadhiel+atlas-pm@mail.grokbot.com`, default workspace ACM Lab `8ebc87ea-…`; project Agent Atlas lead)
  - Pigi PM → `--profile pigi-pm` (`yadhiel+pigi-pm@mail.grokbot.com`, default workspace ACM Lab `8ebc87ea-…`; project Pigi · 邮件客户端基座 lead)
  - Agent 研究主管 → `--profile agent-research` (`yadhiel+agent-research@mail.grokbot.com`, default workspace ACM Lab `8ebc87ea-…`; project 个人 Agent 基础设施实验室 lead)
  - Other PM bots: use their own box profile when one exists; **if this bot has no box Multica profile joined to the target workspace**, fall back to `tr-mini-m4` with `--profile desktop-api.multica.ai` (below).
- Always use a neutral cwd such as `/tmp`. Prefer python over shell loops.
- **Never** start `multica daemon` on the Linux box.

### Use tr-mini-m4 only for local macOS state

Operations that touch Mini disk, Desktop App, or local runtime need **Shell with machineId** `ca3768cb-7c60-4a1b-8df9-b9ac90325362` (`tr-mini-m4`):

- Multica Desktop App / `daemon` (App manages the daemon; do not `multica daemon restart` — quit and reopen the App).
- Task worktrees: `~/multica_workspaces_desktop-api.multica.ai/<workspace>/<issue>-<hash>/workdir/<repo>`
- `git bundle` of an unpushed worktree; push/open PR from the original task worktree
- `~/Workspace/agents-lab` sync after an approved merge (`git pull --ff-only`) and `launchctl kickstart -k gui/$(id -u)/one.yic.multica-board` for Board/Atlas on `127.0.0.1:8765`
- `~/multica-handoff/` reads/writes (副调度 playbook, helpers)

On Mini: CLI is App-bundled at `/Applications/Multica.app/Contents/Resources/app.asar.unpacked/resources/bin/multica`, symlinked as `~/.local/bin/multica`. Prefix with `GODEBUG=tlsmlkem=0`. Never run the CLI inside a task workdir (a `.multica/daemon_task_context.json` there switches into task mode / "No server configured"). zsh does not word-split variables: write the full command inline.

## Auth / profile (required)

```bash
# Box (preferred for API): bot's own profile
multica --profile agent-steward …          # Agent Steward
multica --profile atlas-pm …               # Atlas PM
multica --profile pigi-pm …                # Pigi PM
multica --profile agent-research …         # Agent 研究主管
multica --profile <bot-profile> auth status

# Mini fallback (bots without a box profile) / local macOS state
multica --profile desktop-api.multica.ai --workspace-id <id> …
multica --profile desktop-api.multica.ai auth status
```

Never print tokens; never store PATs in memory.

## Workspace

`multica --profile <profile> workspace list --output json`. Known: ACM Lab `8ebc87ea-27f2-42c4-90f6-24a04e64d3f5`; re-list if unsure. Prefer `--output json` (also for `issue comment list`).

## Comments, mentions and triggers

- Write comment bodies to a UTF-8 file and use `--content-file`; same for `--description-file` on create.
- A comment only triggers an agent with `[@Name](mention://agent/<uuid>)`; plain `@Name` triggers nobody.
- But any plain comment on an issue already assigned to an agent may start a run. FYI comments are not side-effect free: check live assignee, active runs and comment history first.
- To leave a note without triggering: `issue assign <id> --unassign`, comment, then restore with `--to-id <agent-id> --no-start`. Never combine `--unassign` with `--no-start`.
- To dispatch or convey an approved action: assign with `--no-start`, then post **one** explicit task comment with the agent mention. Don't auto-start and then mention again (double run).
- Closing a sub-issue fires a system `children_done` run on the parent's assigned agent. Don't make acceptance/review issues children of the implementation issue; create them as top-level issues in the project. Don't change workspace default rules to dodge this.
- If a write's result is uncertain, check history before retrying. Cancel only a verified duplicate run by id; never kill multica/daemon processes by name.

## Approvals, pushing and merging

- Push, open PR and merge each need explicit user approval naming the issue and action. Plan approval is not push/merge approval.
- Record the approval on the implementation issue itself (target, action, branch, limits), not only on a dispatch or review issue.
- Push from the original task worktree on Mini, not from `~/Workspace/agents-lab`. First verify issue, branch, accepted HEAD, clean tree and existing PRs; never re-checkout over an existing task worktree. If the worktree is missing or HEAD differs, stop and report.
- `~/Workspace/agents-lab` is only for syncing main after an approved merge (`git pull --ff-only`) and verifying. Keep untracked user files; no force push, no git config changes, no skipping hooks.

## Direct Approval Relay by PM Bots（已定执行人的批准直连传达）

When the user, **in this PM bot's own chat**, approves by naming the **issue + action** (and **SHA** when push/PR/merge/deploy needs it), and the executor is already determined:

1. Confirm the approval text names issue + action (+ SHA/limits). Do not invent missing fields.
2. On the **target implementation issue**, check live assignee, active runs, and recent comments (avoid double-wake / stray wake).
3. If the assignee must change (e.g. to a DevOps agent for 代码或需部署的 PR 合并/部署, or back to the change author for push/开 PR). 治理类纯文档 PR 的合并不改派 DevOps、不在 Multica 单上 @ 唤醒，转告 Agent Steward。  
   `multica … issue assign <issue-id> --to-id <agent-uuid> --no-start`
4. Post **exactly one** `--content-file` comment on that same issue whose body includes  
   `[@Agent Name](mention://agent/<agent-uuid>)` plus the approved action, SHA, and limits.  
   Never `assign` with auto-start and then mention (double run). Never also route the same approval through 副调度 or Steward.
5. Status-only approvals (改状态) stay on authorization B′: `issue update --no-start --status <状态>` — no comment, no assignee change, no wake.
6. Out of scope for PM direct relay (still 副调度): first-time executor selection, independent acceptance/review orchestration (`验收人 ≠ 实现人`, unpushed worktree/bundle gate), ACM-487 / Wakeup patrol. 上述首次选派/独立验收请求与「需要你做：批准…」写在目标实现单，不写在 ACM-487。Cross-project / governance / agent-config still goes to Steward.

## Board / Agent Atlas service

- launchd job `one.yic.multica-board` on Mini, port 8765, serves code straight from `~/Workspace/agents-lab`.
- After an approved merge touching `multica-board/`: on Mini sync main, run affected tests, then `launchctl kickstart -k gui/$(id -u)/one.yic.multica-board`, check `curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8765/` is 200, then verify the affected page/API. 200 alone is not acceptance.
- This does not authorize restarting the bridge, daemon or other services; new services (e.g. a collector) need separate approval.

## 副调度 inbox (ACM Lab)

- **Upgrade inbox** ACM-487 `01a16e7b-c903-7443-b22f-68fcb1d11ace` (patrol escalate / daily pack / decisions that do not yet have a target implementation issue). Do not write first-time executor selection or 「需要你做：批准…」 for an already existing target issue onto ACM-487. 副调度 agent `9bfe8713-ce7e-499b-830e-423223a64480`. Live manual: `~/multica-handoff/fu-diaodu/playbook.md` on Mini (authoritative over snapshots; see §17).
- Old inbox ACM-216 `01a14a4e-0c6b-745f-a168-948eade9f5f4` is retired (cancelled; marked duplicate of ACM-487). Do not post new dispatches there.
- A comment on the upgrade inbox wakes 副调度 when it is assigned/listening; it opens, dispatches and follows up issues. Push/merge approvals must name issue and action. The inbox stays open and is never a parent.
- 副调度 only dispatches, follows up and does first-pass review; no coding or research itself. Independent testing/acceptance goes to a different agent than the implementer, preferring Builder · Codex.
- The original status bridge and the dispatch sidecar `one.yic.multica-dispatch-sidecar` are independent; don't change or stop either without approval. Playbook notes sidecar may already be stopped for the ACM-216→487 cutover — verify live before assuming either state.
- Wakeups: only time-boxed one-off rules for a specific authorized wait, each logged with issue, condition, rule id, target, rounds, deadline and disable/rollback command. Never reopen done issues to manufacture a pilot; a rule firing never means auto-READY or auto-merge.

## Local helpers (any Mac)

For read-only forensics, handoff mechanical writes, or Computer Use that Multica workspace agents cannot do: load **grok-bot-helpers** and run scripts under `~/multica-handoff/helpers/` on a registered macOS machine (not Multica-only, not mini-only). Research bodies still go through Multica issues.

## Model-cost routing (dispatch rule)

Third-party models (e.g. Opus via Cursor) draw a small monthly quota; the runtime's own models (Grok, Composer) draw a larger one. When splitting or assigning work:

1. Expensive-model agents (design lead) only get judgment work: information architecture and design direction, design/code review, final acceptance verdict.
2. Execution work goes to own-model agents: implementation, small fixes, fixtures/mocks/docs, scripted check runs, backend, tests, bridge/ops scripts.
3. Split a frontend task into two issues or steps: a short design/acceptance-checklist step for the design lead, then implementation for the implementer. Acceptance: the implementer runs the checklist as scripts and posts a summary table plus screenshots; the design lead only reads that summary and gives the verdict.
4. Pin agent models explicitly (`agent update --model …`); avoid empty/auto model on cost-sensitive runtimes.
5. If the expensive quota is running low, pause dispatching to the expensive agent and tell the user.

## Mini Cursor / Antigravity 默认代理（用户规则 t47u，2026-11-06）

Multica CLI **无 runtime 级默认 env**（`runtime` 无 env/set-env；只能 `agent env get|set`）。因此：

1. **凡绑定 mini（`tr-mini-m4`）上 `provider=cursor` 或 `antigravity` runtime 的 agent**，`custom_env` 默认必须含：
   - `HTTPS_PROXY=http://127.0.0.1:7890`
   - `HTTP_PROXY=http://127.0.0.1:7890`
2. **新建 / 复制 / 导入**这类 agent 时立刻写入上述两 key（用 `--custom-env-stdin`，勿把敏感 env 打到 stdout/`ps`）。
3. 若已有 `HTTPS_PROXY`/`HTTP_PROXY` 且指向**其他非空地址**：不覆盖，报告待确认。
4. 只改 `custom_env`；不改 model / runtime / instructions；不动 issue；不重启 daemon。
5. 盘点台账参考 mini：`~/Backups/multica-ops-20261106/mini-cursor-agy-proxy-rule-20261106.txt`。

## Operating rules

1. Confirm profile + workspace + auth before create/update/delete.
2. Destructive or mass mutations: preview, then confirm with the user unless they named the exact action.
3. Prefer CLI over the GUI; prefer box CLI for API ops, Mini only for local state.
4. Summarize in plain language; keep issue identifiers visible.
5. Scope: Multica orchestration only.
6. Mini Cursor/Antigravity agents always get the 7890 proxy env (see section above).

## Quick health check

```bash
# Box API profiles
cd /tmp && multica --profile agent-steward version && multica --profile agent-steward auth status
multica --profile atlas-pm auth status && multica --profile pigi-pm auth status && multica --profile agent-research auth status

# Mini (local state / fallback for bots without a box profile)
cd /tmp && GODEBUG=tlsmlkem=0 multica --profile desktop-api.multica.ai version
multica --profile desktop-api.multica.ai auth status
multica --profile desktop-api.multica.ai daemon status
```
