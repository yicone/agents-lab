import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
const issues = JSON.parse(readFileSync(new URL("./fixtures/layout-long/issues.json", import.meta.url), "utf8"));
const skills = JSON.parse(readFileSync(new URL("./fixtures/layout-long/skills.json", import.meta.url), "utf8"));
const scenarios = JSON.parse(readFileSync(new URL("./fixtures/scenarios.json", import.meta.url), "utf8"));

test("B1 layer list scrolls inside the group instead of growing the page", () => {
  const block = css.slice(css.indexOf(".layer-table, .layer-groups"), css.indexOf(".layer-table h3"));
  assert.match(block, /max-width:\s*100%/);
  assert.match(block, /min-width:\s*0/);
  assert.match(block, /overflow-x:\s*auto/);
  const table = css.slice(css.indexOf(".layer-table table, .layer-groups table"), css.indexOf(".layer-table th"));
  assert.match(table, /width:\s*max-content/);
  assert.match(table, /min-width:\s*100%/);
  assert.equal(css.includes("100vw"), false);
});

test("B2 narrow drawer tracks the layout viewport and can scroll long text", () => {
  const drawer = css.slice(css.indexOf(".drawer {"), css.indexOf(".drawer[hidden]"));
  assert.match(drawer, /width:\s*min\(420px,\s*100%\)/);
  assert.match(drawer, /overflow-wrap:\s*anywhere/);
  assert.doesNotMatch(drawer, /100vw/);
  const narrow = css.slice(drawer.indexOf("@media (max-width: 420px)"), drawer.indexOf(".drawer[hidden]"));
  assert.match(narrow, /left:\s*0/);
  assert.match(narrow, /right:\s*0/);
  assert.match(narrow, /width:\s*auto/);
  const head = css.slice(css.indexOf(".drawer-head > :first-child"), css.indexOf(".drawer-close"));
  assert.match(head, /min-width:\s*0/);
  assert.match(css.slice(css.indexOf(".drawer-close {"), css.indexOf(".drawer-close:hover")), /flex:\s*none/);
});

test("layout-long fixture is long enough to fail the old page and drawer", () => {
  assert.deepEqual(scenarios["layout-long"], ["meta", "issues", "skills"]);
  const title = issues.items.find((item) => item.identifier === "ACM-510").title;
  assert.match(title, /NarrowLayerListColumnTokenThatMustScrollInsideTheGroup/);
  const path = skills.items[0].canonical_path;
  assert.match(path, /LocalLongSkillCanonicalPathSegmentThatMustStayReachableInsideTheNarrowSkillsDrawer/);
  assert.ok(path.split("/").some((part) => part.length >= 80), path);
});
