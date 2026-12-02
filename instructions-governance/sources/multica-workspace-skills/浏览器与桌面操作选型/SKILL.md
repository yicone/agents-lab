---
name: 浏览器与桌面操作选型
description: >-
  在需要阅读或操作网页、已登录站点，或操作 macOS 非浏览器界面之前使用。
  用于在 ego-browser CLI、Codex Computer Use 与 agent-desktop 之间选型。
---

# 浏览器与桌面操作选型

这是 ACM Lab Multica agent 选择操作方式的单一权威源。正文自包含；不要去读 Grok Bot 的同名全局 skill（那边的 agent 才看得到）。其他说明只引用本 skill，不各抄一份。

适用机器：tr-mini-m4。先确认 `ego-browser` 在 PATH，本机已装 ego lite。

## 四条选法

1. **读或操作网页（含已登录站点）**：默认在宿主 shell 跑 `ego-browser` CLI。Codex 的 ego 插件只是把同一套 ego-browser skill 打包进去，不是另一种方法。提交表单、加购、下单前必须先得到用户批准。
2. **不是浏览器的 macOS 原生 App**：用 agent-desktop（辅助功能树，不按 App 弹窗授权，权限授给启动它的宿主程序），或 Computer Use。
3. **ego lite 自己的原生弹窗、下载框等窗口层界面**：用 Computer Use。
4. **无头批量**：先用 ego-browser。Computer Use 只在确认目标 App 已在放行名单、且无头运行确实能通过后才作备选。

Codex Computer Use 只在必须在可见的 ego lite 窗口里真点、并且有人能批准或已经允许时，才作为网页操作的备选。不要为了普通读页去走 CU。

## 各方式的前提

- **ego-browser**：先运行 `ego-browser skill` 读取当前指南，再用 `ego-browser nodejs` 执行脚本（从标准输入传入，不接受脚本文件路径）。在宿主 shell 直接运行不需要放宽 Codex 沙箱；在 Codex 的 workspace-write 沙箱里可能失败。
- **Computer Use**：仅 Codex runtime 具备。目标 App 必须已在 Codex 的 Computer Use 放行名单里，名单要在有人值守的会话里由用户点 Always allow 写入；聊天里说「总是允许」不算。无头 `approval: never` 运行不会弹窗，名单里没有就直接拒绝。Cursor / Antigravity / Devin / Hermes 没有 CU，读网页一律用宿主 shell 的 ego-browser。
- **agent-desktop**：启动它的宿主程序要有辅助功能和屏幕录制权限。

## 读网页的三条注意（已实测）

1. **等渲染完再读**：很多页面（如京东商品页）是脚本渲染的，`goto` 返回不等于可读。等到标题或价格（如「¥」）出现再读；刚打开就读只会拿到空壳。不要写死旧 CSS 选择器，优先读整页正文或 snapshot。
2. **隔离的是标签，不是登录**：ego-browser 的独立 TaskSpace 不碰用户自己的标签，但默认沿用浏览器配置里的 Cookie 和登录状态。读到的价格、地址、会员价可能是该账号的个性化结果，不是匿名公开价；报告时要写明。
3. **读整页、按已选规格判断**：运费等信息可能在首屏以下；页面上的「无货」可能只属于未选中的其他规格。按当前已选规格判断价格和库存，必要时提取整页文本。

## 通用边界

- 遇到登录墙、验证码、风控页：停下，报告当时页面，交给用户。
- 用完关闭自己开的 TaskSpace 或窗口，不动用户原有的标签和空间。
- 报告里写明用的是哪种方式、是否沿用了登录状态、哪些是读到的、哪些是推断。

## Multica 注意

- Devin runtime（含 fusion）的既有说明写过：Multica 绑定的 skills 会写到 workdir 下的 `.minimax/skills`，默认可能读不到；需要时直接打开该目录。其他 runtime 是否自动注入，以当时环境为准，不要假设一定已在上下文里。
