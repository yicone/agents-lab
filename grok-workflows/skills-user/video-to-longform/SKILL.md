---
name: video-to-longform
description: >-
  use this when turning a YouTube/Bilibili (or other subtitled) video into a
  detailed Chinese reading-version longform note for Obsidian/Logseq — not a
  short summary; captions first, local mlx-whisper if needed, no OpenAI key by
  default
---
# video-to-longform

Turn a video into a **精读长文** (blog-style reading version), not a short summary. Based on Jiayuan Zhang (@jiayuan_jy) “阅读版本” prompt (2025-08-10), adapted for Agent + vault workflows.

## When to use

- User pastes a YouTube / Bilibili URL and wants a long note they can read instead of watching
- A backlog JSONL item (`status: keep` or `queued` after triage) should become a vault note
- Explicit ask for 阅读版 / 长文整理 / video → article

Do **not** use for: one-line TL;DR, highlight-only digests, or media download.

## Inputs

Accept any of:

1. Video URL (+ optional title/author if already known)
2. Path to a backlog JSONL row / object with `url`, `title`, `author`, `platform`, `id`
3. Pre-fetched transcript text (skip ingest)

If only a URL is given, resolve metadata during ingest.

## Pipeline (do in order)

### 1. Ingest transcript (cheap → expensive)

Prefer captions; never download full video unless captions fail and local Whisper is needed.

**YouTube**

- Use `yt-dlp` with the user's Netscape `cookies.txt` (not `--cookies-from-browser` for unsupported browsers like Dia)
- Prefer: `--write-auto-sub --write-sub --skip-download --sub-langs "zh.*,en.*"`, convert to plain text with optional `[MM:SS]` cues
- Prefer Chinese tracks when present (`zh-Hans` / `zh-Hant` / `zh-TW`); do not accidentally pick `en-zh-*` auto-translations when a Chinese source track exists

**Bilibili**

- Prefer official/AI captions or authenticated API transcript when available
- Reuse existing logged-in session / cookies; do not scrape logged-out
- Watch-later list tools may need `bilibili_api.get_toview_list` style APIs if CLI returns empty items

**Whisper fallback (no captions)**

- Default: **local** ASR on Apple Silicon via `mlx-whisper` (or `whisper.cpp`). **Do not require an OpenAI API key.**
- LM Studio is for local LLMs, not the default ASR path.
- Only use cloud Whisper if the user explicitly opts in and a secret is already configured through the secure secret flow — never ask them to paste a key in chat.
- Extract audio only (`ffmpeg` mono 16 kHz) for transcription; still avoid full video download when possible.

**Other platforms**

- Only if `yt-dlp` or a known caption API works; otherwise stop and say transcript unavailable

Normalize into plain text with optional `[MM:SS]` cues when timestamps exist. Keep source language; do not translate the transcript before writing the article unless the user asks.

### 2. Write the reading-version article

Feed **metadata + full transcript** into the model using the prompt below. Output language: **Chinese** (unless user specifies otherwise). Proper nouns stay in original script with （中文释义） when helpful.

Aim for JY depth: each thematic subsection and each framework block should be **substantive (≥ ~500 Chinese characters)** — expand from the transcript; do not pad with speculation. If the source is too thin, write shorter and say so.

#### Core prompt (JY 阅读版本)

```
你将把一段视频重写成"阅读版本"，按内容主题分成若干小节；目标是让读者通过阅读就能完整理解视频讲了什么，就好像是在读一篇 Blog 版的文章一样。

输出要求：

1. Metadata
- Title
- Author
- URL

2. Overview
用一段话点明视频的核心论题与结论。

3. 按照主题来梳理
- 每个小节都需要根据视频中的内容详细展开，让我不需要再二次查看视频了解详情，每个小节不少于 500 字。
- 若出现方法/框架/流程，将其重写为条理清晰的步骤或段落。
- 若有关键数字、定义、原话，请如实保留核心词，并在括号内补充注释。

4. 框架 & 心智模型（Framework & Mindset）
可以从视频中抽象出什么 framework & mindset，将其重写为条理清晰的步骤或段落，每个 framework & mindset 不少于 500 字。

风格与限制：
- 永远不要高度浓缩！
- 不新增事实；若出现含混表述，请保持原意并注明不确定性。
- 专有名词保留原文，并在括号给出中文释义（若转录中出现或能直译）。
- 要求类的问题不用体现出来（例如 > 500 字）。
- 避免一个段落的内容过多，可以拆解成多个逻辑段落（使用 bullet points）。
```

#### Soft upgrades (optional, keep JY intent)

- If timestamps exist, lightly annotate major section heads with `[MM:SS]` range — never let timestamps replace substance
- If no extractable framework exists, omit section 4 rather than inventing one
- For very short videos (< ~5 min), still expand for reading, but do not pad with speculation

### 3. Vault note shape

Write a single markdown note. Suggested frontmatter (adjust to vault conventions if they already exist):

```yaml
---
title: "<video title>"
source: "<url>"
author: "<channel or uploader>"
platform: youtube|bilibili|other
video_id: "<yt:… or bili:BV…>"
created: <YYYY-MM-DD>
type: video-longform
status: noted
caption_source: native|auto|<lang>|mlx-whisper|other
---
```

Body = the reading-version article (Metadata can live in frontmatter; still keep a short Overview in body).

**Path convention** (default SoT — Logseq vault disk):

`pages/视频转长文%2F<YYYY-MM-DD>-<slug>.md`

- Logseq page title / namespace: `视频转长文/<YYYY-MM-DD>-<slug>` (`%2F` is the on-disk encoding of `/`)
- This is the durable landing zone for longform; do **not** write under removed `00-Inbox/notes/video-longform/` (or any other `00-Inbox/notes/…` path)
- Prefer Logseq HTTP / vault write skills when available; otherwise Edit the vault file on disk per vault `AGENTS.md`

### 4. Backlog bookkeeping (when sourced from JSONL)

If the item came from a backlog JSONL file (path may live under vault Inbox tooling or an external backlog dir — follow the caller's path):

1. Set `status` to `noted`
2. Set `note_path` to the vault-relative path of the new note (e.g. `pages/视频转长文%2F<YYYY-MM-DD>-<slug>.md`)
3. Do not delete the JSONL row

### 5. Report back

Tell the user:

- Note path
- Title + one-line Overview
- Caption source used (native / auto / local Whisper)
- Any uncertainty flags (missing segments, unavailable video)

## Anti-patterns

- Short bullet “summary” instead of expanded sections
- Inventing quotes, numbers, or frameworks not in the transcript
- Downloading full video by default
- Requiring OpenAI API keys for ordinary Whisper fallback
- Depending on Multica, BibiGPT, or claude-video as hard requirements (optional references only)
- Mixing RSS inflow with backlog longform in one file
- Writing longform into removed `00-Inbox/notes/…` paths

## Dependencies (environment)

Expect on the machine that holds cookies/session:

- `yt-dlp`, and for Bilibili a working authenticated CLI/API path
- User-exported `cookies.txt` when browser cookie APIs are unsupported
- Local Whisper (`mlx-whisper` preferred on Apple Silicon) for caption-less videos
- Write access to the Logseq vault (`pages/…` including `%2F` namespaced pages)

System install / proxy / browser cookie extraction belongs to the OS efficiency assistant, not this skill.
