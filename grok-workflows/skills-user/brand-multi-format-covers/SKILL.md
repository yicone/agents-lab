---
name: Brand multi-format covers
description: >-
  use this when creating or adapting blog heroes, OG/featured images, X large
  cards, or Xiaohongshu covers from a source screenshot or illustration —
  multi-format export with safe zones and Type A/B/C
---
# Brand multi-format covers

## When
User (or another agent) asks for blog hero, featured/OG, X card, Xiaohongshu cover/post art, or “出一套图 / 多尺寸导出”. Prefer this over ad-hoc one-off sizing.

## Before designing
1. Confirm **用途列表** (which of: site hero, OG, X large, 小红书封面, 小红书正文图). Default if unclear: site hero + OG.
2. Confirm **封面类型** if site hero:
   - **A Product crop** — tools/UI (dark/neutral substrate + centered key UI)
   - **B Abstract / diagram** — architecture/method
   - **C Quiet gradient** — light essays
3. If a site-specific spec exists (e.g. `blog-hero-spec.md` under a shared workspace), **read it first** and follow it for in-site heroes.
4. Do **not** modify git repos unless the user explicitly asks; deliver files to the agreed share path and name them clearly.

## Size presets (export masters)

| Slot | Canvas | Ratio | Notes |
|---|---|---|---|
| Site hero (yic-style) | 1400×700 or 1200×600 | **2:1** | In-page + list `object-cover`; focus in center ~80% |
| Featured / OG | **1200×630** | ~1.91:1 | Universal link preview |
| X large card | **1200×675** | 16:9 | `summary_large_image`; OG 1200×630 often OK but prefer native if X-primary |
| 小红书封面 | **1080×1440** | **3:4** | Feed-first; bold, one idea, large type OK |
| 小红书方图 | **1080×1080** | 1:1 | Optional alternate |
| 小红书横图 | 1080×608 or 1200×630 | ~16:9 / 1.91:1 | Less common for covers |

Safe zone: keep critical UI/text inside the **center ~66–80%**. Preview at ~200px wide before delivery.

## Visual rules (all slots)
- One focus per image; no marketing-poster clutter (neon, stickers, stacked badges).
- Site hero: usually **no full article title** on the image (HTML already has H1). OG / 小红书 may use a **short** headline if it aids tap-through.
- Raw full-desktop screenshots are not covers — crop the key panel, enlarge, place on clean substrate.
- Avoid white-in-white “frame in frame”; use dark/neutral or soft gradient backing + light shadow.
- Keep a **small set of style families** consistent across a site (A/B/C), not a new look every post.
- Real product UI → **deterministic composite** (Pillow / CLI). Abstract/gradient → generation OK. Do not redraw logos/UI and claim photoreal accuracy.

## Pipeline
1. Ingest source (screenshot / prior art / brief).
2. Choose type A/B/C (or 小红书-native layout).
3. Build a **wide master** at the largest needed ratio for that job (often 2:1 or 1.91:1), then derive crops — or export slot-native canvases when ratios diverge (2:1 vs 3:4).
4. For Product crop: extract key UI → round corners → soft shadow → center on substrate → check safe zone.
5. Export PNG for UI; JPG/WebP OK for gradients/photos. Filenames: kebab-case, e.g. `<slug>-hero.png`, `<slug>-og.png`, `<slug>-x.png`, `<slug>-xhs-cover.png`.
6. Deliver **1–2 options** with a short tradeoff note (Chinese if user prefers). Paths only; no silent repo edits.
7. Optionally ping the requesting brand/ops agent with final paths.

## Tool preference (agent)
1. Pillow (or venv) for crop/composite/shadow/resize.
2. Optional: ImageMagick/`sharp`, `rembg`, Playwright for capture.
3. Agent image CLIs (e.g. agentbrush) when available for validate + batch resize.
4. Generative image tools only for B/C or 小红书 illustration — not for faithful UI panels.

## Quality checklist
- [ ] Correct canvas for each requested slot
- [ ] Focus readable at thumbnail size
- [ ] Safe zone respected
- [ ] Style matches A/B/C (or stated 小红书 direction)
- [ ] Files named and saved to agreed path
- [ ] Brief取舍说明; repo untouched unless asked
