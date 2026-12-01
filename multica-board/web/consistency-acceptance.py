#!/usr/bin/env python3
"""ACM-389 cross-page consistency checks. Screenshots: 1440/390, light/dark.

Writes a checklist next to the screenshots. Does not change the dev server.
"""

import json
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

PORT = 8876
ROOT = Path(__file__).resolve().parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parents[3] / "acm-389-shots"


def serve():
    handler = partial(SimpleHTTPRequestHandler, directory=str(ROOT))
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd


CSS_CHECKS = """
() => {
  const find = (selector) => {
    for (const sheet of document.styleSheets) {
      let rules;
      try { rules = sheet.cssRules; } catch { continue; }
      for (const rule of rules) {
        if (rule.selectorText === selector) return rule;
      }
    }
    return null;
  };
  const value = (selector, prop) => find(selector)?.style.getPropertyValue(prop).trim() || "";
  const top = document.querySelector("header.topbar")?.innerText || "";
  return {
    quiet: value(".skill-row.quiet", "opacity"),
    stale: value(".is-stale, .plan-expired, .is-dim", "opacity"),
    matrixHead: value(".matrix thead th", "background-color") || value(".matrix thead th", "background"),
    group: value(".matrix .group-row th", "background"),
    usage: value(".usage-col", "border-top-color") || value(".usage-col", "border-top"),
    anomaly: value(".skills-anomaly", "color"),
    badge: value(".tab-badge", "color"),
    layout: !!find(".board-layout"),
    oldLayout: !!find(".skills-layout"),
    oldQueue: !!find(".skills-queue"),
    topHasInbox: top.includes("收件箱"),
    topHasRunning: top.includes("运行监控"),
    topHasConfigure: top.includes("配置管理"),
    topHasMap: top.includes("地图"),
  };
}
"""


LAYER_COLORS = """
() => {
  const paint = (name) => {
    const probe = document.createElement("span");
    probe.style.backgroundColor = `var(${name})`;
    document.body.append(probe);
    const color = getComputedStyle(probe).backgroundColor;
    probe.remove();
    return color;
  };
  const bgOf = (selector) => {
    const node = document.querySelector(selector);
    return node ? getComputedStyle(node).backgroundColor : "";
  };
  return {
    th: bgOf(".layer-table th"),
    groupsTh: bgOf(".layer-groups th"),
    h3: bgOf(".layer-table h3"),
    groupsH3: bgOf(".layer-groups > section > h3"),
    panel2: paint("--panel-2"),
    bg: paint("--bg"),
  };
}
"""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    httpd = serve()
    rows = []

    def check(name, ok, detail=""):
        rows.append({"item": name, "result": "pass" if ok else "fail", "detail": detail})
        print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 900}, color_scheme="light")
            page.on("pageerror", lambda err: check(f"pageerror {err}", False))
            origin = f"http://127.0.0.1:{PORT}/index.html?mock"
            page.goto(f"{origin}#/configure/skills", wait_until="networkidle")
            page.wait_for_selector("main h2")
            css = page.evaluate(CSS_CHECKS)
            check("G11 quiet opacity 0.62", css["quiet"] == "0.62", css["quiet"])
            check("G10 stale opacity 0.62", css["stale"] == "0.62", css["stale"])
            check("G16 board-layout exists", css["layout"] is True)
            check("G16 old skills-layout gone", css["oldLayout"] is False)
            check("G16 old skills-queue gone", css["oldQueue"] is False)
            check("G14 badge text uses on-warn token", "1c1408" in css["badge"].lower() or css["badge"].startswith("var("), css["badge"])
            check("顶栏四项仍在", css["topHasInbox"] and css["topHasRunning"] and css["topHasConfigure"] and css["topHasMap"])
            check("Skills 页有 h2", page.locator("main h2").first.inner_text() == "skills")
            check("G16 queue class", page.locator("aside.attention-queue").count() == 1)
            check("G16 bucket class", page.locator("section.queue-bucket").count() > 0)
            check("G5 collapse control after expand", _collapse(page))
            check("G9 readonly sentence", "页面只读，不代为执行。复制命令后在自己的终端运行。" in _open_skill(page))
            check("G7 copy failure text", _copy_fail(page))

            page.goto(f"{origin}#/running", wait_until="networkidle")
            page.wait_for_selector(".provider")
            page.locator(".provider").first.click()
            active = page.evaluate("""() => {
              const node = document.querySelector(".provider.active");
              if (!node) return "";
              const style = getComputedStyle(node);
              return style.backgroundColor + " " + style.borderTopColor;
            }""")
            check("G2 provider selected uses info background", "232, 240, 253" in active or "info" in active, active)
            check("Agents 页有 h2", page.locator("main h2").first.inner_text() == "Agent 状态")

            page.goto(f"{origin}#/decide", wait_until="networkidle")
            page.wait_for_selector("main h2")
            check("待批准页有 h2", "待批准" in page.locator("main h2").first.inner_text())

            page.goto(f"{origin}#/map", wait_until="networkidle")
            layer = page.evaluate("""() => {
              const probe = document.createElement("span");
              probe.className = "layer-badge";
              probe.style.setProperty("--cell", "var(--layer-l5)");
              document.body.append(probe);
              const color = getComputedStyle(probe).backgroundColor;
              probe.remove();
              return color;
            }""")
            check("G14 layer badge painted from --layer-l5", layer not in ("", "rgba(0, 0, 0, 0)"), layer)

            for theme, label in (("light", "亮色"), ("dark", "暗色")):
                page.emulate_media(color_scheme=theme)
                page.set_viewport_size({"width": 1440, "height": 900})
                page.goto(f"http://127.0.0.1:{PORT}/index.html?mock=atlas#/map/all?seg=all", wait_until="networkidle")
                page.wait_for_selector(".layer-table th")
                page.wait_for_selector(".layer-groups > section > h3")
                page.keyboard.press("Escape")
                page.wait_for_function("() => document.querySelector('#drawer')?.hidden === true")
                colors = page.evaluate(LAYER_COLORS)
                check(
                    f"G1 层清单表头 {label} 为 panel-2",
                    colors["th"] == colors["panel2"] and colors["groupsTh"] == colors["panel2"] and colors["th"] not in ("", "rgba(0, 0, 0, 0)"),
                    f"{colors['th']} / {colors['groupsTh']} vs {colors['panel2']}",
                )
                check(
                    f"G1 层清单分组 {label} 为 bg",
                    colors["h3"] == colors["bg"] and colors["groupsH3"] == colors["bg"] and colors["h3"] != colors["th"],
                    f"{colors['h3']} / {colors['groupsH3']} vs {colors['bg']}",
                )
                page.evaluate("() => document.querySelector('.layer-groups')?.scrollIntoView({block:'start'})")
                file = OUT / f"layers-1440-{theme}.png"
                page.screenshot(path=str(file), full_page=False)
                check(f"shot {file.name}", file.stat().st_size > 1000, str(file.stat().st_size))

            for width, height in ((1440, 900), (390, 844)):
                for theme in ("light", "dark"):
                    page.emulate_media(color_scheme=theme)
                    page.set_viewport_size({"width": width, "height": height})
                    for name, route, selector in (
                        ("skills", "#/configure/skills", "main h2"),
                        ("agents", "#/running", ".provider"),
                        ("decide", "#/decide", "main h2"),
                    ):
                        page.goto(f"{origin}{route}", wait_until="networkidle")
                        page.wait_for_selector(selector)
                        page.keyboard.press("Escape")
                        page.wait_for_function("() => document.querySelector('#drawer')?.hidden === true")
                        page.evaluate("() => window.scrollTo(0, 0)")
                        file = OUT / f"{name}-{width}-{theme}.png"
                        page.screenshot(path=str(file), full_page=False)
                        check(f"shot {file.name}", file.stat().st_size > 1000, str(file.stat().st_size))
            _overflow(page, check)
            browser.close()
    finally:
        httpd.shutdown()

    (OUT / "checklist.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    failed = [row for row in rows if row["result"] != "pass"]
    print(f"{len(rows) - len(failed)} pass, {len(failed)} fail")
    return 1 if failed else 0


LAYER_OVERFLOW = """
() => {
  const root = document.documentElement;
  const fits = (rect, box) => rect.right <= box.right + 2 && rect.left < box.right && rect.right > box.left;
  const tables = [...document.querySelectorAll(".layer-table")].map((table) => {
    const inner = [...table.querySelectorAll("table")].sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0];
    const header = inner.querySelector("thead th:last-child");
    const box = () => table.getBoundingClientRect();
    table.scrollLeft = Math.max(0, header.getBoundingClientRect().right - box().right);
    const lastInside = fits(header.getBoundingClientRect(), box());
    table.scrollLeft = 0;
    return { sw: table.scrollWidth, cw: table.clientWidth, lastInside };
  });
  const token = [...document.querySelectorAll("td")].find((td) => (td.textContent || "").includes("NarrowLayer"));
  const wrap = token.closest(".layer-table");
  const range = document.createRange();
  range.selectNodeContents(token);
  const endRect = () => [...range.getClientRects()].at(-1);
  wrap.scrollLeft = Math.max(0, endRect().right - wrap.getBoundingClientRect().right);
  const tokenInside = fits(endRect(), wrap.getBoundingClientRect());
  wrap.scrollLeft = 0;
  return {
    innerWidth: window.innerWidth,
    clientWidth: root.clientWidth,
    scrollWidth: root.scrollWidth,
    tables,
    tokenInside,
    wide: tables.some((item) => item.sw > item.cw + 1),
  };
}
"""


DRAWER_OVERFLOW = """
() => {
  const read = () => {
    const drawer = document.querySelector("#drawer");
    const box = drawer.getBoundingClientRect();
    const close = document.querySelector(".drawer-close").getBoundingClientRect();
    const node = [...drawer.querySelectorAll(".mono")].find((el) => (el.textContent || "").includes("LocalLongSkill"));
    const start = node.getBoundingClientRect();
    drawer.scrollLeft = drawer.scrollWidth;
    const end = node.getBoundingClientRect();
    const scrolled = drawer.getBoundingClientRect();
    const reached = end.right <= scrolled.right + 2 && end.left < scrolled.right;
    drawer.scrollLeft = 0;
    return {
      x: Math.round(box.x),
      right: Math.round(box.right),
      width: Math.round(box.width),
      sw: drawer.scrollWidth,
      cw: drawer.clientWidth,
      closeX: Math.round(close.x),
      closeRight: Math.round(close.right),
      innerWidth: window.innerWidth,
      clientWidth: document.documentElement.clientWidth,
      pageScroll: document.documentElement.scrollWidth,
      pathX: Math.round(start.x),
      pathRight: Math.round(end.right),
      reached,
    };
  };
  document.documentElement.style.scrollbarGutter = "";
  const natural = read();
  document.documentElement.style.scrollbarGutter = "stable";
  const gutter = read();
  document.documentElement.style.scrollbarGutter = "";
  return { natural, gutter };
}
"""


def _overflow(page, check):
    origin = f"http://127.0.0.1:{PORT}/index.html?mock=layout-long"
    for theme in ("light", "dark"):
        page.emulate_media(color_scheme=theme)
        for width, height in ((390, 844), (1440, 900)):
            page.set_viewport_size({"width": width, "height": height})
            page.goto(f"{origin}#/map/all?seg=all", wait_until="networkidle")
            page.wait_for_selector(".layer-table th")
            page.keyboard.press("Escape")
            page.wait_for_function("() => document.querySelector('#drawer')?.hidden === true")
            metrics = page.evaluate(LAYER_OVERFLOW)
            label = f"B1 {width} {theme}"
            check(
                f"{label} page has no horizontal overflow",
                metrics["scrollWidth"] <= metrics["clientWidth"],
                f"scroll {metrics['scrollWidth']} client {metrics['clientWidth']}",
            )
            columns_ok = all(item["lastInside"] for item in metrics["tables"]) and metrics["tokenInside"]
            if width == 390:
                check(
                    f"{label} columns scroll inside the table",
                    metrics["wide"] and columns_ok,
                    f"wide {metrics['wide']} token {metrics['tokenInside']} tables {metrics['tables']}",
                )
            else:
                colors = page.evaluate(LAYER_COLORS)
                check(
                    f"G1 {theme} layer header stays panel-2 and group stays bg",
                    colors["th"] == colors["panel2"] and colors["groupsTh"] == colors["panel2"] and colors["h3"] == colors["bg"] and colors["h3"] != colors["th"],
                    f"{colors['th']} / {colors['h3']} vs {colors['panel2']} / {colors['bg']}",
                )
                top = page.locator("header.topbar").inner_text()
                check(
                    f"顶栏 {theme} still has the four sections",
                    all(name in top for name in ("收件箱", "运行监控", "配置管理", "地图")),
                    top.replace("\n", " ")[:80],
                )
                check(f"{label} last column visible", columns_ok, f"token {metrics['tokenInside']} tables {metrics['tables']}")
            shot = OUT / f"b1-layers-{width}-{theme}.png"
            page.screenshot(path=str(shot))
            check(f"shot {shot.name}", shot.stat().st_size > 1000, str(shot.stat().st_size))

            page.goto(f"{origin}#/configure/skills", wait_until="networkidle")
            page.locator(".skill-row").first.click()
            page.wait_for_selector("#drawer:not([hidden])")
            page.wait_for_selector("#drawer .mono")
            drawer = page.evaluate(DRAWER_OVERFLOW)
            for kind in ("natural", "gutter"):
                box = drawer[kind]
                inside = box["x"] >= -1 and box["right"] <= box["innerWidth"] + 1 and box["closeX"] >= 0 and box["closeRight"] <= box["innerWidth"] + 1
                check(
                    f"B2 {width} {theme} {kind} drawer stays inside the viewport",
                    inside and box["pathX"] >= -1 and box["reached"],
                    f"x {box['x']} right {box['right']} close {box['closeX']}-{box['closeRight']} path {box['pathX']}->{box['pathRight']} sw {box['sw']}/{box['cw']}",
                )
                check(
                    f"B2 {width} {theme} {kind} page has no horizontal overflow",
                    box["pageScroll"] <= box["clientWidth"] + 1,
                    f"scroll {box['pageScroll']} client {box['clientWidth']}",
                )
            shot = OUT / f"b2-drawer-{width}-{theme}.png"
            page.screenshot(path=str(shot))
            check(f"shot {shot.name}", shot.stat().st_size > 1000, str(shot.stat().st_size))
            page.locator("#drawer .drawer-close").click()
            page.wait_for_function("() => document.querySelector('#drawer').hidden === true")
            check(f"B2 {width} {theme} drawer closes", page.locator("#drawer").is_hidden())

    page.emulate_media(color_scheme="light")
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"http://127.0.0.1:{PORT}/index.html?mock=mcp#/configure/mcp", wait_until="networkidle")
    page.locator(".skill-row").first.click()
    page.wait_for_selector("#drawer:not([hidden])")
    page.locator("#drawer .drawer-close").click()
    page.wait_for_function("() => document.querySelector('#drawer').hidden === true")
    check("1440 MCP drawer opens and closes", page.locator("#drawer").is_hidden())


def _open_skill(page):
    page.goto(f"http://127.0.0.1:{PORT}/index.html?mock#/configure/skills", wait_until="networkidle")
    page.locator(".skill-row").first.click()
    page.wait_for_selector("#drawer .command")
    return page.locator("#drawer").inner_text()


def _collapse(page):
    page.goto(f"http://127.0.0.1:{PORT}/index.html?mock#/configure/skills", wait_until="networkidle")
    more = page.get_by_role("button", name="显示其余")
    if more.count() == 0:
        return True
    more.first.click()
    page.wait_for_timeout(50)
    return page.get_by_role("button", name="收起到 8 条").count() > 0


def _copy_fail(page):
    _open_skill(page)
    page.evaluate("""() => {
      const deny = () => Promise.reject(new Error("denied"));
      Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: deny } });
      document.execCommand = () => false;
    }""")
    page.locator("#drawer .command button").first.click()
    page.wait_for_timeout(80)
    return page.locator("#drawer .command button").first.inner_text() == "复制失败，请手抄"


if __name__ == "__main__":
    sys.exit(main())
