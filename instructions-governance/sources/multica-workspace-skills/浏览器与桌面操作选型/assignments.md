# 浏览器与桌面操作选型 — agent 挂载清单

- Skill 名称：浏览器与桌面操作选型
- Skill id：`2b347e88-ad70-46c9-b631-513761942f6e`
- Workspace：ACM Lab `8ebc87ea-27f2-42c4-90f6-24a04e64d3f5`
- 正文文件：同目录 `SKILL.md`（与线上 `skill get --with-content` 正文一致）
- 正文 sha256：`b9cf9e6554a1b44bb972db704e14e0e6ad779b35435f933f75a99b405ce53213`
- 线上创建并挂载：2026-12-02 11:57–11:58（Asia/Singapore，UTC+8）
- 方式：`multica agent skills add`（追加，不覆盖原有 skill）；未改 agent 说明、model 或其他字段

id 与 sha256 记在本清单和上级 README，不写入 `SKILL.md` frontmatter，以免归档正文与线上哈希不一致。

## A 组（9）

| 名称 | Agent id | 挂载后的 skills（均为 enabled） |
|---|---|---|
| 前端实现 · Codex | `1f78b893-990b-4a05-8b94-8b67d2e0d4bd` | colgrep-search, 浏览器与桌面操作选型 |
| 前端实现 · Cursor | `b259d980-fe63-42c8-9ede-cb4148241019` | colgrep-search, 浏览器与桌面操作选型 |
| Builder · Codex | `5305f7b9-52b7-4aa3-9c6d-180f3490c50d` | colgrep-search, 浏览器与桌面操作选型 |
| Builder · Cursor | `a916556c-1e70-4710-ab68-80d7f057970d` | colgrep-search, knowledge-routing, mem-distill, 浏览器与桌面操作选型 |
| Builder · Cursor Opus | `abc6436e-ea28-44e2-b5ac-d2b057be31ab` | colgrep-search, knowledge-routing, mem-distill, 浏览器与桌面操作选型 |
| Builder · Devin fusion | `18276dcc-100c-41f9-b407-4c630f3fc7a8` | colgrep-search, 浏览器与桌面操作选型 |
| Builder · Devin fusion+ | `b58801e3-4372-4a4b-aa35-7d4fc931596a` | colgrep-search, 浏览器与桌面操作选型 |
| 通用 · Codex | `55584579-68e9-40e1-885e-4e1d850adf94` | 浏览器与桌面操作选型 |
| UI 设计师 · Astra | `f39a512a-4659-4add-8661-9fd828565b61` | 浏览器与桌面操作选型 |

## B 组（8）

| 名称 | Agent id | 挂载后的 skills（均为 enabled） |
|---|---|---|
| UI 设计师 · Antigravity Opus | `ac704b6e-3fed-48c8-a1cb-8042a7262f7a` | 浏览器与桌面操作选型 |
| UI 设计师 · Cursor Opus | `4f2ffa51-501a-4b4a-bd85-a88ab9b9cb89` | 浏览器与桌面操作选型 |
| 调研 · Codex | `55a9164f-ddd3-4ca8-a6a5-13b14e2e6bca` | 浏览器与桌面操作选型 |
| 调研 · Cursor Grok | `26fa49a0-1ea5-4e21-9dbb-3bac37f34a64` | 浏览器与桌面操作选型 |
| 调研 · Antigravity | `395cf952-5551-404c-b17a-201669521866` | 浏览器与桌面操作选型 |
| 调研 · Devin free | `5a9cf748-d8d8-4d5b-9989-284ac9fbebc1` | 浏览器与桌面操作选型 |
| 产品体验研究员 · Antigravity | `ab5d117b-2045-4d42-ac8c-91328fd40895` | 浏览器与桌面操作选型 |
| 产品体验研究员 · Cursor Grok | `0504cfc0-068f-41ba-be02-3ea6d48ce78a` | 浏览器与桌面操作选型 |
