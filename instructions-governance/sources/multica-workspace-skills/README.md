# multica-workspace-skills

ACM Lab Multica **workspace skill** 的 Git 归档：线上已落地的 skill 正文，以及当时的 agent 挂载清单。这不是 Grok Bot 全局 skill，也不是 Steward 治理规则 skill（后者见 `grok-skills/`）。

本目录不是 Multica 线上 skill 的自动同步源。变更流程与治理文档入库相同：先改线上 skill / 挂载，再开单、提交、开 PR，核对只改文档后由 Steward 合并。

不要把本目录登记进 `sources/index.json`（该文件目前只收 agents/bots），也不要把正文写入 `grok-bots-manifest.json`。

其他现行 workspace skill（如 colgrep-search）尚未收入本目录；本目录只归档已批准入库的条目。

## 对照

| id | 名称 | 正文 sha256（与线上 SKILL 正文一致） | 挂载 |
|---|---|---|---|
| `2b347e88-ad70-46c9-b631-513761942f6e` | 浏览器与桌面操作选型 | `b9cf9e6554a1b44bb972db704e14e0e6ad779b35435f933f75a99b405ce53213` | 见 [`浏览器与桌面操作选型/assignments.md`](浏览器与桌面操作选型/assignments.md)（17 个 agent，ACM-1061） |
