import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { presentRunMetrics, renderRunMetrics, writeControlTags } from "./run-metrics-view.js";

const payload = JSON.parse(readFileSync(new URL("./fixtures/run-metrics.json", import.meta.url), "utf8"));

function vnode(tag, attrs, ...children) {
  return { tag, attrs: attrs || {}, children: children.flat(Infinity).filter((child) => child != null && child !== false) };
}

function textOf(node) {
  if (node == null || node === false) return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  return (node.children || []).map(textOf).join("");
}

function section(nodes, label) {
  const found = [];
  const walk = (node) => {
    if (!node || typeof node !== "object") return;
    if (node.attrs?.["aria-label"] === label) found.push(node);
    for (const child of node.children || []) walk(child);
  };
  for (const node of nodes) walk(node);
  assert.equal(found.length, 1, label);
  return textOf(found[0]);
}

function render(route = {}) {
  return renderRunMetrics({ h: vnode, route, runMetrics: payload, setRoute() {} });
}

test("the page shows the report rates, coverage, rework bound, and reconciliation", () => {
  const window = payload.report.windows["14d"];
  const nodes = render();
  const page = textOf({ children: nodes });
  const rates = section(nodes, "双成功率");
  assert.match(rates, new RegExp(`${window.success_rate.including_cancelled.numerator} / ${window.success_rate.including_cancelled.denominator}`));
  assert.match(rates, new RegExp(`${window.success_rate.excluding_cancelled.numerator} / ${window.success_rate.excluding_cancelled.denominator}`));
  assert.match(rates, /含取消/);
  assert.match(rates, /不含取消/);
  assert.match(page, /已知/);
  assert.match(page, /未知/);
  assert.match(page, /缺失/);
  const rework = section(nodes, "返工下限");
  const lower = window.rework.rework_rate_lower_bound;
  assert.match(rework, new RegExp(`${lower.numerator} / ${lower.denominator}`));
  assert.match(rework, /不提供/);
  assert.match(rework, /lower_bound_only|下限/);
  const recon = section(nodes, "runtime reconciliation");
  assert.match(recon, /10/);
  assert.match(recon, /12/);
  assert.match(recon, /未复核/);
  assert.match(recon, /unknown 硬禁用否/);
  assert.match(recon, /历史 quota 排除否/);
  assert.match(recon, /排除名单0/);
  assert.match(recon, /agent-quota/);
  assert.match(section(nodes, "evidence"), /FR-004-QUOTA-TEXT/);
  assert.match(section(nodes, "数据缺口"), /gemini/);
  assert.equal(writeControlTags(nodes).length, 0);
  assert.match(page, /data-readonly|只读/);
  assert.doesNotMatch(page, /全部 workspace/);
});

test("a single pre-aggregated filter is shown and a cross filter is not recomputed", () => {
  const group = payload.report.windows["14d"].groups.by_agent["agent-quota"].success_rate;
  const one = textOf({ children: render({ magent: "agent-quota" }) });
  assert.match(one, new RegExp(`${group.including_cancelled.numerator} / ${group.including_cancelled.denominator}`));
  assert.match(one, /预聚合 agent agent-quota/);
  const crossed = section(render({ mws: "ws-1", magent: "agent-1" }), "双成功率");
  assert.match(crossed, /不重算/);
  assert.match(crossed, /7 \/ 11/);
  assert.doesNotMatch(crossed, /预聚合 agent/);
});

test("search narrows evidence and leaves the window rate in place", () => {
  const nodes = render({ q: "this-matches-nothing" });
  assert.match(section(nodes, "双成功率"), /7 \/ 11/);
  assert.match(section(nodes, "evidence"), /逐条 evidence 0 条/);
});

test("missing scheduling fields stay missing instead of yes, zero, or none", () => {
  const report = structuredClone(payload.report);
  delete report.scheduling;
  const nodes = renderRunMetrics({ h: vnode, route: {}, runMetrics: { ...payload, report } });
  const recon = section(nodes, "runtime reconciliation");
  const gaps = section(nodes, "数据缺口");
  assert.match(recon, /unknown 硬禁用missing/);
  assert.match(recon, /历史 quota 排除missing/);
  assert.match(recon, /排除名单missing/);
  assert.match(recon, /历史 quota agent：missing/);
  assert.match(recon, /信号 missing/);
  assert.doesNotMatch(recon, /历史 quota 排除是/);
  assert.doesNotMatch(recon, /排除名单0/);
  assert.doesNotMatch(recon, /历史 quota agent：无/);
  assert.doesNotMatch(recon, /信号 0/);
  assert.match(gaps, /historical_quota_excludes_agent 缺失/);
  assert.doesNotMatch(gaps, /报告含历史 quota 排除名单/);
});

test("explicit false and empty scheduling lists stay distinct from missing", () => {
  const report = structuredClone(payload.report);
  report.scheduling = {
    unknown_hard_disable: false,
    historical_quota_excludes_agent: false,
    excluded_agent_ids: [],
    historical_quota_agent_ids: [],
    historical_quota_note: "",
    signals: [],
  };
  const recon = section(renderRunMetrics({
    h: vnode,
    route: {},
    runMetrics: { ...payload, report },
  }), "runtime reconciliation");
  assert.match(recon, /unknown 硬禁用否/);
  assert.match(recon, /历史 quota 排除否/);
  assert.match(recon, /排除名单0/);
  assert.match(recon, /历史 quota agent：空/);
  assert.match(recon, /信号 0 条/);
  const scheduling = recon.slice(recon.indexOf("调度信号")).replace("unknown 硬禁用", "");
  assert.doesNotMatch(scheduling, /missing|unknown|无/);
});

test("a missing snapshot has no write controls", () => {
  const nodes = renderRunMetrics({
    h: vnode,
    route: {},
    runMetrics: { ok: false, readonly: true, writes: [], message: "还没有快照。", report: null },
  });
  assert.match(textOf({ children: nodes }), /还没有快照/);
  assert.equal(writeControlTags(nodes).length, 0);
});

const WORKSPACE = "8ebc87ea-27f2-42c4-90f6-24a04e64d3f5";

function shadowPayload(shadow) {
  return { ...payload, shadow };
}

test("an enabled shadow stays read-only and a closed switch shows no suggestion", () => {
  const enabled = {
    enabled: true,
    status: "enabled",
    readonly: true,
    writes: [],
    dispatch_changed: false,
    workspace_id: WORKSPACE,
    message: "已启用只读影子建议。",
    in_scope_run_count: 3,
    excluded_other_workspace_run_count: 2,
    suggestions: [{
      runtime_id: "rt-hermes",
      signature: "agent_error.provider_server_error",
      sample_count: 3,
      mark: "provider_unstable",
      suggested_route: { action: "avoid_runtime", applied: false },
    }],
  };
  const nodes = renderRunMetrics({ h: vnode, route: {}, runMetrics: shadowPayload(enabled) });
  const box = section(nodes, "影子建议");
  assert.match(box, /rt-hermes/);
  assert.match(box, /样本 3/);
  assert.match(box, /避开该 runtime/);
  assert.match(box, /未执行/);
  assert.match(box, /批准范围已记录/);
  const titles = [];
  const walkTitles = (node) => {
    if (!node || typeof node !== "object") return;
    if (node.attrs?.title) titles.push(String(node.attrs.title));
    for (const child of node.children || []) walkTitles(child);
  };
  for (const node of nodes) walkTitles(node);
  assert.ok(titles.some((title) => title.includes(WORKSPACE)));
  assert.match(box, /范围内 run 3/);
  assert.match(box, /范围外 run 2/);
  assert.match(box, /未改派单/);
  assert.equal(writeControlTags(nodes).length, 0);

  const elsewhere = section(renderRunMetrics({
    h: vnode,
    route: { mws: "other-workspace" },
    runMetrics: shadowPayload(enabled),
  }), "影子建议");
  assert.match(elsewhere, /不展示建议/);
  assert.match(elsewhere, /建议 1 条/);
  assert.doesNotMatch(elsewhere, /rt-hermes/);

  const closed = section(renderRunMetrics({
    h: vnode,
    route: {},
    runMetrics: shadowPayload({
      enabled: false,
      status: "disabled",
      readonly: true,
      writes: [],
      dispatch_changed: false,
      message: "S8 未启用。只读展示运行指标，不生成建议。",
      suggestions: enabled.suggestions,
    }),
  }), "影子建议");
  assert.match(closed, /不生成建议/);
  assert.match(closed, /建议 0 条/);
  assert.doesNotMatch(closed, /rt-hermes/);

  const unsafe = section(renderRunMetrics({
    h: vnode,
    route: {},
    runMetrics: shadowPayload({ ...enabled, dispatch_changed: true }),
  }), "影子建议");
  assert.match(unsafe, /不展示，也不执行/);
  assert.doesNotMatch(unsafe, /rt-hermes/);
});

test("evidence body uses issue, agent and time, and keeps the run UUID on the title", () => {
  const report = structuredClone(payload.report);
  const run = report.runs[0];
  run.run_id = "5305f7b9-1111-4111-8111-111111111111";
  run.issue_identifier = "ACM-1";
  run.agent_name = "Builder";
  const nodes = renderRunMetrics({ h: vnode, route: {}, runMetrics: { ...payload, report } });
  const page = textOf({ children: nodes });
  assert.doesNotMatch(page, /[0-9a-f]{8}-[0-9a-f]{4}-/);
  assert.match(page, /ACM-1 · Builder/);
  const summaries = [];
  const walk = (node) => {
    if (!node || typeof node !== "object") return;
    if (node.tag === "summary" && String(node.attrs?.title || "").includes(run.run_id)) summaries.push(node);
    for (const child of node.children || []) walk(child);
  };
  for (const node of nodes) walk(node);
  assert.equal(summaries.length, 1);
  const quota = report.runs.find((item) => item.failure_class === "quota");
  assert.match(page, new RegExp(`状态 ${quota.status}`));
  assert.match(page, new RegExp(`失败分类 ${quota.failure_class}`));
});

test("filter options prefer a name and keep a full UUID out of the label when the dimension has none", () => {
  const report = structuredClone(payload.report);
  const WS = "8ebc87ea-27f2-42c4-90f6-24a04e64d3f5";
  const AGENT = "5305f7b9-1111-4111-8111-111111111111";
  const NAMED_AGENT = "cccccccc-dddd-4eee-8fff-000000000001";
  const RUNTIME = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee";
  const NAMED_RUNTIME = "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff";
  const ISSUE = "01234567-89ab-4cde-8fab-0123456789ab";
  const NAMED_ISSUE = "11111111-2222-4333-8444-555555555555";
  const window = report.windows["14d"];
  const bare = { run_count: 1 };
  window.groups.by_workspace = { [WS]: { ...bare } };
  window.groups.by_agent = { [AGENT]: { ...bare }, [NAMED_AGENT]: { ...bare } };
  window.groups.by_runtime = { [RUNTIME]: { ...bare }, [NAMED_RUNTIME]: { ...bare } };
  window.groups.by_issue = { [ISSUE]: { ...bare }, [NAMED_ISSUE]: { ...bare } };
  report.runtime_reconciliation.runtimes.push({
    runtime_id: NAMED_RUNTIME,
    name: "Codex Mini",
    provider: "codex",
    status: "online",
  });
  window.rework.chains.push({
    issue_id: NAMED_ISSUE,
    issue_identifier: "ACM-9",
    confidence: "explicit",
    reason: "retry",
    evidence_ids: [],
    note: "",
  });
  report.runs = [{
    run_id: "r1",
    agent_id: AGENT,
    runtime_id: RUNTIME,
    workspace_id: WS,
    issue_id: ISSUE,
    anchor_at: window.end,
    status: "succeeded",
  }];
  const nodes = renderRunMetrics({ h: vnode, route: {}, runMetrics: { ...payload, report } });
  const options = [];
  const walk = (node) => {
    if (!node || typeof node !== "object") return;
    if (node.tag === "option" && node.attrs?.value) options.push(node);
    for (const child of node.children || []) walk(child);
  };
  for (const node of nodes) walk(node);
  const byValue = Object.fromEntries(options.map((node) => [node.attrs.value, node]));
  const uuidRe = /[0-9a-f]{8}-[0-9a-f]{4}-/i;
  for (const node of options) {
    assert.doesNotMatch(textOf(node), uuidRe);
    if (uuidRe.test(String(node.attrs.value))) assert.equal(node.attrs.title, node.attrs.value);
  }
  assert.equal(textOf(byValue[WS]), WS.slice(0, 13));
  assert.equal(textOf(byValue[AGENT]), AGENT.slice(0, 13));
  assert.equal(textOf(byValue[RUNTIME]), RUNTIME.slice(0, 13));
  assert.equal(textOf(byValue[ISSUE]), ISSUE.slice(0, 13));
  assert.equal(byValue[WS].attrs.title, WS);
  assert.equal(textOf(byValue[NAMED_RUNTIME]), "Codex Mini");
  assert.equal(byValue[NAMED_RUNTIME].attrs.title, NAMED_RUNTIME);
  assert.equal(textOf(byValue[NAMED_ISSUE]), "ACM-9");
  assert.equal(byValue[NAMED_ISSUE].attrs.value, NAMED_ISSUE);
  assert.doesNotMatch(textOf({ children: nodes }), uuidRe);

  const named = renderRunMetrics({
    h: vnode,
    route: { magent: NAMED_AGENT },
    runMetrics: { ...payload, report },
    agents: [{ id: NAMED_AGENT, name: "Builder" }],
  });
  const namedOptions = [];
  const walkNamed = (node) => {
    if (!node || typeof node !== "object") return;
    if (node.tag === "option" && node.attrs?.value === NAMED_AGENT) namedOptions.push(node);
    for (const child of node.children || []) walkNamed(child);
  };
  for (const node of named) walkNamed(node);
  assert.equal(namedOptions.length, 1);
  assert.equal(textOf(namedOptions[0]), "Builder");
  assert.equal(namedOptions[0].attrs.title, NAMED_AGENT);
  assert.equal(namedOptions[0].attrs.value, NAMED_AGENT);
  assert.doesNotMatch(textOf({ children: named }), uuidRe);
  assert.match(textOf({ children: named }), /预聚合 agent Builder/);
});

test("the running subnav points at the read-only page", () => {
  const app = readFileSync(new URL("./app.js", import.meta.url), "utf8");
  assert.match(app, /#\/running\/metrics", "运行指标"/);
  assert.match(app, /renderRunMetrics/);
  assert.match(app, /getJSON\("run-metrics"\)/);
});
