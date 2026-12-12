import { agentColumns, recentRuns, timeUTC8, agentFocusControl, COPY, pageHead, visibleLabel } from "./ia-view.js";
import { BOUNDARY_COLUMNS, DUTY_COLUMNS, RUNTIME_COLUMNS, boundaryText, quotaText, safeConfigText } from "./agent-config.js";
import { createRuntimeConfig } from "./runtime-config.js";
import { runtimeIcon } from "./runtime-mark.js";
import { QUEUED_RUN, classifyIssue, scopedAttentionSummary } from "./attention.js";
import {
  decideQueue,
  filterDecide,
  formatSince,
  formatWait,
  inboxBadgeModel,
  pickAcmLab,
  readStatusChanges,
  recentMotion,
} from "./decide.js";
import { aggregateLayers, availabilityFromReport, issueLayer, layerAvailability, layerLabel, matchesLayer, modelFromReport } from "./layers.js";
import { filterChrome, scopeNote, workspaceFilterBar, currentScopeLabel } from "./filter-bar.js";
import { applyPatch, canonicalHash, formatHash, navGroup, historyWrite, locationHash, parseHash, redirectHash, setSkillTools, stepLayer, viewForKey } from "./route.js";
import { agentOrigin, assessFocus, describeOrigin, drawerSnap, focusFailureError, mcpForSkill, mcpMatches, mcpRef, parentRoute, rehydrateDrawer, resolveMcp, resolveSkill, skillOrigin, skillsForMcp } from "./deep-link.js";
import { mapPlanDetail, mapPlanList } from "./plan-api.js";
import { createPlanReads } from "./plan-reads.js";
import { clockLine, composeTarget, findPlan, formatSel, hashOk, outsideCount, parseSel, planCatalog, renderPlanDrawer, renderPlanList, renderPlanNew, renderPlanReview, selectionLabel, workspaceAllowList } from "./plan.js";
import { captureScroll, placeChildren, restoreScroll } from "./view-mount.js";
import { badgeOf, renderSkillDrawer, renderSkills, skillsRefreshKey, skillKey, skillRowId } from "./skills.js";
import { EVIDENCE_SCOPE, reasonText, renderEvidence, sourceChipState } from "./evidence.js";
import { badgeOf as mcpBadgeOf, badgeTitle as mcpBadgeTitle, badgeTone as mcpBadgeTone, mcpRowId, renderMcp, renderMcpDrawer } from "./mcp.js";
import { copyWithFallback } from "./copy.js";
import { renderHooks } from "./hooks.js";
import { setMcpTools } from "./route.js";
import { contentKey as skillContentKey, loadSkillContent as requestSkillContent } from "./skill-content.js";
import { renderUsage, usageAlert, usageRefreshKey, usageSignal } from "./usage.js";
import { metricsScopeNote, renderRunMetrics, runMetricsRefreshKey } from "./run-metrics-view.js";
import { agentQueryFields, kindSwitch, renderAgentDrawer, renderBotDrawer, renderBotPage, skillRecords } from "./agents-view.js";
import { hmOf, renderInstructionDiff } from "./instruction-diff.js";
import { drawerCommands, drawerLayer, layerBar, renderLayer, renderMap } from "./view-atlas.js";

const MOCK_PARAM = new URLSearchParams(location.search).get("mock");
const MOCK = MOCK_PARAM !== null;
const MOCK_SCENARIO = MOCK && /^[a-z][a-z-]*$/.test(MOCK_PARAM) ? MOCK_PARAM : "";
const META_POLL_MS = 15_000;
const SKILLS_LIST_SCROLL = ".table-wrap.sticky-head";
let renderedView = "";
let runtimeConfig = null;
let scrollRestoreGen = 0;
const STALE_DAY_OPTIONS = [1, 3, 7, 14];
const QUOTA_KINDS = new Set(["quota", "rate_limit"]);
const CLOSED_CATEGORIES = new Set(["done", "cancelled", "canceled"]);
const LANE_LIMIT = 30;

const ERROR_KIND_LABEL = {
  quota: "额度",
  rate_limit: "限流",
  auth: "鉴权",
  network: "网络",
  timeout: "超时",
  model_unavailable: "模型不可用",
  daemon_restart: "daemon 重启",
  cancelled: "已取消",
  process: "进程失败",
  unknown: "未知错误",
};

const COLLECTOR_HINT = {
  auth: "CLI 认证失败。在你自己的终端确认已登录，且 --profile 指向要用的那一份登录配置。",
  process: "CLI 无法运行。确认 multica 已安装，或用 --multica-bin 指定路径。",
  network: "网络不通。检查网络或代理后，后端会在下一轮自动重试。",
  timeout: "CLI 调用超时。检查网络；也可以调大 --timeout。",
  rate_limit: "被限流，后端会在下一轮自动重试。",
  quota: "额度不足，后端会在下一轮自动重试。",
};
const COLLECTOR_HINT_DEFAULT = "查看运行后端的终端输出（加 -v 更详细）。";

function publicError(message) {
  if (typeof message !== "string") return message;
  return message.replace(/--profile\b/g, "\0").replace(/\bprofile\b/gi, "登录配置").replaceAll("\0", "--profile");
}

const STATUS_LABEL = {
  backlog: "Backlog",
  todo: "Todo",
  in_progress: "进行中",
  in_review: "待验收",
  blocked: "受阻",
  done: "完成",
  cancelled: "取消",
};

const RUN_STATUS_LABEL = {
  queued: "排队",
  dispatched: "已派发",
  waiting_local_directory: "等待目录",
  running: "运行中",
  completed: "完成",
  failed: "失败",
  cancelled: "取消",
};

const LANES = [
  { id: "delivery_anomaly", title: "交付异常", hint: "completed，但最终输出为上游错误" },
  { id: "failed", title: "运行失败", hint: "最近一次 run 失败" },
  { id: "blocked", title: "受阻", hint: "status = blocked" },
  { id: "review", title: "待验收", hint: "status = in_review" },
  { id: "stale", title: "停滞", hint: "todo / 进行中，无活动 run，超过阈值无活动" },
];

const state = {
  meta: null,
  issues: [],
  agents: [],
  bots: null,
  instructionSources: { agents: {}, bots: {} },
  instructionDiff: { status: "idle", data: null, error: null, checkedAt: null, lastOkAt: null, filter: "", expanded: new Set() },
  runtimes: [],
  recentWindowH: 24,
  ownerInventory: {},
  fetchError: null,
  route: parseHash(location.hash),
  staleDays: Number(localStorage.getItem("mb.staleDays")) || 3,
  drawer: null,
  expandedMcp: new Set(),
  expandedLanes: new Set(),
  changes: null,
  changesNote: null,
  layerReport: null,
  layerError: null,
  skills: null,
  evidence: null,
  evidenceLoading: false,
  mcp: null,
  hooks: null,
  usage: null,
  runMetrics: null,
  reviewDays: [30, 90, 180].includes(Number(localStorage.getItem("aa.skillReviewDays"))) ? Number(localStorage.getItem("aa.skillReviewDays")) : 90,
  expandedSkills: new Set(),
  skillContent: new Map(),
  skillContentReq: new Map(),
  planRaw: false,
  planList: [],
  planListLoaded: false,
  planListLoading: false,
  planListComplete: true,
  planDirectoryError: null,
  planListError: "",
  planDetails: new Map(),
  planDetailErrors: new Map(),
  planDetailLoading: new Set(),
};

const planReads = createPlanReads(state, {
  fetchList: async () => mapPlanList(await fetchJSON("/api/plans", "plans")),
  fetchDetail: async (id) => mapPlanDetail(await fetchJSON(`/api/plans/${encodeURIComponent(id)}`, "plan")),
  onUpdate: () => render(),
});

// ---------- data ----------

class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function fetchJSON(url, label) {
  const res = await fetch(url, { cache: "no-store", headers: { Accept: "application/json" } });
  if (!res.ok) {
    let detail = `${res.status}`;
    let code = "";
    try {
      const body = await res.json();
      if (body?.error?.message) detail += ` ${body.error.message}`;
      if (typeof body?.error?.code === "string") code = body.error.code;
      else if (typeof body?.code === "string") code = body.code;
    } catch {}
    const error = new HttpError(res.status, `${label}: ${detail}`);
    if (code) error.code = code;
    throw error;
  }
  return res.json();
}

let mockScenarios;

async function getJSON(name) {
  if (!MOCK) return fetchJSON(`/api/${name}`, name);
  if (MOCK_SCENARIO) {
    mockScenarios ??= fetchJSON("fixtures/scenarios.json", "scenarios");
    const overrides = (await mockScenarios)[MOCK_SCENARIO] ?? [];
    if (overrides.includes(name)) return fetchJSON(`fixtures/${MOCK_SCENARIO}/${name}.json`, name);
  }
  return fetchJSON(`fixtures/${name}.json`, name);
}

async function getRuns(it) {
  if (!MOCK) {
    const path = `/api/issues/${encodeURIComponent(it.workspace_id)}/${encodeURIComponent(it.id)}/runs`;
    return fetchJSON(path, "runs");
  }
  if (MOCK_SCENARIO) {
    try {
      const local = await fetchJSON(`fixtures/${MOCK_SCENARIO}/runs.json`, "runs");
      if (local.by_issue?.[it.key]) return { generated_at: local.generated_at, items: local.by_issue[it.key] };
    } catch {}
  }
  const all = await fetchJSON("fixtures/runs.json", "runs");
  const items = all.by_issue?.[it.key];
  if (!items) throw new HttpError(404, "runs: 404 issue not in cache");
  return { generated_at: all.generated_at, items };
}

async function loadInstructionSources() {
  try {
    const payload = await fetchJSON("instruction-sources.json", "instruction-sources");
    return {
      agents: payload?.agents && typeof payload.agents === "object" ? payload.agents : {},
      bots: payload?.bots && typeof payload.bots === "object" ? payload.bots : {},
    };
  } catch {
    return { agents: {}, bots: {} };
  }
}

function gitAgent(agent) {
  if (!agent) return null;
  return state.instructionSources?.agents?.[`${agent.workspace_id}/${agent.id}`] || null;
}

function gitBot(bot) {
  if (!bot) return null;
  return state.instructionSources?.bots?.[bot.id] || null;
}

/** The reconciliation endpoint fails closed: surface the server's own message. */
async function loadInstructionDiff() {
  if (MOCK) {
    return { schema: "instruction-diff/v1", generated_at: new Date(now()).toISOString(),
      summary: { total: 0, aligned: 0, modified: 0, stale: 0, split: 0, withheld: 0 },
      freshness: { board: "fresh", agent: "fresh", bot: "fresh" },
      live_sources: { agent: "board-cache", bot: "local-roster-cache" },
      source_errors: {}, inaccessible_workspaces: [], items: [] };
  }
  const res = await fetch("/api/instruction-diff", { cache: "no-store", headers: { Accept: "application/json" } });
  let payload = null;
  try {
    payload = await res.json();
  } catch {
    payload = null;
  }
  if (!res.ok) {
    const err = payload?.error && typeof payload.error === "object" ? payload.error : {};
    throw Object.assign(
      new Error(typeof err.message === "string" && err.message ? err.message : `HTTP ${res.status}`),
      { diffCode: typeof err.code === "string" ? err.code : `http_${res.status}` },
    );
  }
  return payload;
}

async function checkInstructionDiff() {
  const d = state.instructionDiff;
  if (d.status === "loading") return;
  d.status = "loading";
  d.error = null;
  render();
  try {
    d.data = await loadInstructionDiff();
    d.error = null;
    d.status = "ok";
    d.checkedAt = d.lastOkAt = now();
  } catch (err) {
    d.error = { code: err.diffCode || "unavailable", message: String(err.message || err) };
    d.status = "error";
    d.checkedAt = now();
  }
  render();
}

async function loadBots() {
  try {
    if (MOCK) return await getJSON("bots");
    return await fetchJSON("/api/bots", "bots");
  } catch (err) {
    return { ok: false, reason: "error", error: String(err.message || err), items: [] };
  }
}

function botsRefreshKey(payload) {
  if (!payload) return "";
  const items = payload.items || [];
  return [payload.ok, payload.reason, payload.account_slot, payload.delivery, items.length, items.map((item) => `${item.id}:${item.updated_at}:${item.unread_count}:${item.description || ""}`).join(",")].join("|");
}

async function loadUsage() {
  try {
    return await getJSON("usage");
  } catch (err) {
    return { error: String(err.message || err) };
  }
}

async function loadRunMetrics() {
  try {
    return await getJSON("run-metrics");
  } catch (err) {
    return { ok: false, readonly: true, writes: [], schema_version: "run-metrics.v0.1", reason: "error", message: String(err.message || err), report: null };
  }
}

async function loadSkills() {
  try {
    if (MOCK) return await getJSON("skills");
    return await fetchJSON(`/api/skills?review_days=${state.reviewDays}`, "skills");
  } catch (err) {
    const parsed = focusFailureError(err);
    return { ok: false, error: { ...parsed, code: parsed.code || "skills_unavailable" }, items: [], attention: { badge: 0, baseline_debt: 0, counts: {}, buckets: {} } };
  }
}

let evidenceToken = 0;

function invalidateEvidence() {
  evidenceToken += 1;
  state.evidence = null;
  state.evidenceLoading = false;
}

async function loadEvidence() {
  try {
    if (MOCK) return await getJSON("evidence-inventory");
    return await fetchJSON("/api/evidence-inventory", "evidence");
  } catch (err) {
    return { ok: false, schema: "atlas.evidence_inventory/v1", read_only: true, error: { code: "unavailable", message: String(err.message || err) }, sources: [], items: [] };
  }
}

async function ensureEvidence() {
  if (!state.route.evidence || state.evidence || state.evidenceLoading) return;
  const token = ++evidenceToken;
  state.evidenceLoading = true;
  const payload = await loadEvidence();
  if (token !== evidenceToken) return;
  state.evidence = payload;
  state.evidenceLoading = false;
  if (state.route.evidence) render();
}

async function loadHooks() {
  try {
    return await getJSON("hooks");
  } catch (err) {
    return { ok: false, error: { message: String(err.message || err) }, sources: [], items: [] };
  }
}

async function loadMcp() {
  try {
    if (MOCK && MOCK_SCENARIO === "mcp-absent") return { ok: false, absent: true };
    return await getJSON("mcp");
  } catch (err) {
    if (err instanceof HttpError && err.status === 404) return { ok: false, absent: true };
    const parsed = focusFailureError(err);
    return { ok: false, error: { ...parsed, code: parsed.code || "mcp_unavailable" } };
  }
}

function mcpRefreshKey(payload) {
  if (!payload) return "";
  return [
    payload.ok === false ? "bad" : "ok",
    payload.absent ? "1" : "",
    JSON.stringify(payload.error || ""),
    payload.generated_at || "",
    payload.attention?.badge ?? "",
    payload.attention?.tone || "",
    JSON.stringify(payload.items || []),
  ].join("|");
}

async function loadChanges() {
  try {
    if (MOCK) return await getJSON("changes");
    return await readStatusChanges((path) => fetchJSON(path, "changes"), Date.now());
  } catch (err) {
    return { error: String(err.message || err) };
  }
}

function applyChanges(payload) {
  if (!payload || payload.error) {
    state.changes = null;
    state.changesNote = payload?.error || "状态迁移不可用";
    return;
  }
  state.changes = payload;
  if (payload.reset) state.changesNote = "reset";
  else if (payload.incomplete) state.changesNote = "incomplete";
  else state.changesNote = null;
}

let changesToken = 0;

async function ensureChanges() {
  if (MOCK || !state.meta) return;
  const gen = state.meta.generated_at ?? "";
  if (state.changesLoadedFor === gen || state.changesLoadingFor === gen) return;
  state.changesLoadingFor = gen;
  const token = ++changesToken;
  state.changesNote = "loading";
  render();
  const payload = await loadChanges();
  if (token !== changesToken) return;
  applyChanges(payload);
  state.changesLoadedFor = gen;
  state.changesLoadingFor = null;
  render();
}

async function refresh(force = false) {
  try {
    const meta = await getJSON("meta");
    const changed = force || !state.meta || meta.generated_at !== state.meta.generated_at;
    const previousSkills = skillsRefreshKey(state.skills);
    const previousBots = botsRefreshKey(state.bots);
    const previousSources = JSON.stringify(state.instructionSources || {});
    const previousUsage = usageRefreshKey(state.usage);
    const previousMetrics = runMetricsRefreshKey(state.runMetrics);
    const previousMcp = mcpRefreshKey(state.mcp);
    const previousHooks = JSON.stringify(state.hooks || null);
    const previousAgents = JSON.stringify([state.agents, state.ownerInventory]);
    const agentsPromise = getJSON("agents");
    // Skills, the Grok roster, and the usage snapshot live beside the issue snapshot, so they reload even when that snapshot is unchanged.
    const skillsPromise = loadSkills();
    const mcpPromise = loadMcp();
    const hooksPromise = loadHooks();
    const botsPromise = loadBots();
    const sourcesPromise = loadInstructionSources();
    const usagePromise = loadUsage();
    const metricsPromise = loadRunMetrics();
    if (changed) {
      const jobs = [getJSON("issues"), agentsPromise, getJSON("runtimes")];
      if (MOCK) jobs.push(loadChanges());
      else jobs.push(getJSON("layers").catch((err) => ({ error: String(err.message || err) })));
      const [issues, agents, runtimes, extra] = await Promise.all(jobs);
      state.issues = issues.items ?? [];
      state.governanceScan = issues.governance_scan;
      state.agents = agents.items ?? [];
      state.recentWindowH = agents.recent_window_h ?? 24;
      state.runtimes = runtimes.items ?? [];
      if (MOCK) {
        applyChanges(extra);
        state.layerReport = null;
        state.layerError = null;
      } else {
        state.changes = null;
        state.changesNote = null;
        state.changesLoadedFor = null;
        state.changesLoadingFor = null;
        changesToken += 1;
        if (extra?.error) {
          state.layerReport = null;
          state.layerError = extra.error;
        } else {
          state.layerReport = extra;
          state.layerError = null;
        }
      }
    }
    state.skills = await skillsPromise;
    if (state.skills?.tools) {
      setSkillTools(state.skills.tools);
      if (state.route.view === "skills" && !state.route.evidence) state.route.tool = parseHash(location.hash).tool;
    }
    state.bots = await botsPromise;
    state.instructionSources = await sourcesPromise;
    state.usage = await usagePromise;
    state.runMetrics = await metricsPromise;
    const mcp = await mcpPromise;
    // A failed MCP read keeps the last good payload, dimmed with the error attached.
    state.mcp = mcp?.ok === false && !mcp.absent && state.mcp?.workspaces ? { ...state.mcp, ok: false, error: mcp.error } : mcp;
    if (state.mcp?.tools) {
      setMcpTools(state.mcp.tools);
      if (state.route.view === "mcp") state.route.tool = parseHash(location.hash).tool;
    }
    state.hooks = await hooksPromise;
    const agentSnapshot = await agentsPromise;
    state.agents = agentSnapshot.items ?? [];
    state.ownerInventory = agentSnapshot.owner_inventory ?? {};
    state.recentWindowH = agentSnapshot.recent_window_h ?? 24;
    const agentsChanged = JSON.stringify([state.agents, state.ownerInventory]) !== previousAgents;
    const skillsChanged = skillsRefreshKey(state.skills) !== previousSkills;
    const botsChanged = botsRefreshKey(state.bots) !== previousBots;
    const sourcesChanged = JSON.stringify(state.instructionSources || {}) !== previousSources;
    const usageChanged = usageRefreshKey(state.usage) !== previousUsage;
    const metricsChanged = runMetricsRefreshKey(state.runMetrics) !== previousMetrics;
    const mcpChanged = mcpRefreshKey(state.mcp) !== previousMcp;
    const hooksChanged = JSON.stringify(state.hooks || null) !== previousHooks;
    state.meta = meta;
    state.fetchError = null;
    if (state.route.evidence && skillsChanged) invalidateEvidence();
    if (changed || agentsChanged || skillsChanged || botsChanged || sourcesChanged || usageChanged || metricsChanged || mcpChanged || hooksChanged) render();
    else renderChrome();
  } catch (err) {
    state.fetchError = { message: String(err.message || err), at: Date.now() };
    renderChrome();
    if (!state.meta) renderMain();
  }
}

function now() {
  if (MOCK && state.meta) {
    const t = Date.parse(state.meta.collector?.last_attempt_at ?? state.meta.generated_at ?? "");
    if (!Number.isNaN(t)) return t;
  }
  return Date.now();
}

// ---------- routing ----------

let adoptedHash = null;

const focusSnaps = new Map();
let historyRestore = false;
let focusTitleToken = "";
let focusTitleSession = null;

function drawerScrollSnap() {
  const drawer = document.getElementById("drawer");
  if (!drawer || drawer.hidden) return null;
  return { top: drawer.scrollTop || 0, left: drawer.scrollLeft || 0 };
}

function applyDrawerScroll(snap) {
  const drawer = document.getElementById("drawer");
  if (!drawer || drawer.hidden || !snap?.drawerScroll) return;
  drawer.scrollTop = snap.drawerScroll.top;
  drawer.scrollLeft = snap.drawerScroll.left;
}

function rememberFocusSnap() {
  const main = document.getElementById("main");
  focusSnaps.set(canonicalHash(location.hash), {
    x: window.scrollX || 0,
    y: window.scrollY || 0,
    list: captureScroll(main, SKILLS_LIST_SCROLL),
    drawer: drawerSnap(state.drawer),
    drawerScroll: drawerScrollSnap(),
  });
}

function setRoute(patch, mode) {
  const active = document.activeElement;
  const label = active instanceof HTMLInputElement ? active.getAttribute("aria-label") : "";
  const caret = active instanceof HTMLInputElement ? [active.selectionStart, active.selectionEnd] : null;
  const r = applyPatch(state.route, patch);
  const hash = formatHash(r);
  let action = historyWrite(location.hash, hash, patch);
  if (mode === "replace" && action === "push") action = "replace";
  if (action === "push") {
    rememberFocusSnap();
    history.pushState({ atlasFocus: !!r.focus, entry: "pushed" }, "", hash);
  } else if (action === "replace") {
    const nextState = mode === "replace" ? { atlasFocus: !!r.focus, entry: "landed" } : history.state;
    history.replaceState(nextState, "", hash);
  }
  state.route = r;
  adoptedHash = hash;
  render();
  if (!label) return;
  const next = document.querySelector(`[aria-label="${CSS.escape(label)}"]`);
  if (next instanceof HTMLInputElement) {
    next.focus();
    if (caret[0] != null) next.setSelectionRange(caret[0], caret[1]);
  }
}

function follow(event, patch) {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button) return;
  event.preventDefault();
  setRoute(patch);
}

function restoreFocusSnap(hash) {
  const snap = focusSnaps.get(canonicalHash(hash));
  if (!snap) return;
  const main = document.getElementById("main");
  const apply = () => {
    restoreScroll(main, snap.list, SKILLS_LIST_SCROLL);
    if (snap.x || snap.y) window.scrollTo(snap.x, snap.y);
    applyDrawerScroll(snap);
  };
  apply();
  requestAnimationFrame(apply);
  setTimeout(apply, 0);
  if (state.route.focus) return;
  const drawer = rehydrateDrawer(snap.drawer, { agents: state.agents, skills: state.skills, mcp: state.mcp });
  if (!drawer) return;
  state.drawer = drawer;
  renderDrawer();
}

function syncFromLocation() {
  const restoring = historyRestore;
  const next = redirectHash(location.hash);
  if (next && next !== location.hash) {
    location.replace(locationHash(next));
    return;
  }
  const route = parseHash(location.hash);
  const hash = formatHash(route);
  state.route = route;
  if (hash === adoptedHash) {
    if (restoring) restoreFocusSnap(location.hash);
    return;
  }
  adoptedHash = hash;
  render();
  if (restoring) {
    focusTitleToken = "";
    restoreFocusSnap(location.hash);
    applyDeepFocus();
    return;
  }
  if (route.focus && history.state?.entry !== "pushed") history.replaceState({ atlasFocus: true, entry: "landed" }, "", location.hash);
}

window.addEventListener("hashchange", syncFromLocation);
window.addEventListener("popstate", () => {
  historyRestore = true;
  syncFromLocation();
  historyRestore = false;
});
window.addEventListener("scroll", syncChromeOffsets, { passive: true });
window.addEventListener("resize", syncChromeOffsets);

// ---------- helpers ----------

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "dataset") Object.assign(el.dataset, v);
      else if (k === "style") for (const [p, val] of Object.entries(v)) el.style.setProperty(p, val);
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

function extLink(href, attrs, ...children) {
  if (!href) return h("span", attrs, ...children);
  return h("a", { ...attrs, href, target: "_blank", rel: "noopener noreferrer" }, ...children);
}

function ago(iso) {
  if (!iso) return "—";
  const s = Math.max(0, (now() - Date.parse(iso)) / 1000);
  if (s < 60) return "刚刚";
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`;
  if (s < 86400) return `${Math.floor(s / 3600)} 小时前`;
  return `${Math.floor(s / 86400)} 天前`;
}

function absTime(iso) {
  return iso ? timeUTC8(iso) : "";
}

function duration(fromIso, toIso) {
  if (!fromIso || !toIso) return "";
  const s = Math.max(0, (Date.parse(toIso) - Date.parse(fromIso)) / 1000);
  if (s < 60) return `${Math.round(s)} 秒`;
  if (s < 3600) return `${Math.round(s / 60)} 分钟`;
  return `${(s / 3600).toFixed(1)} 小时`;
}

function hueOf(str) {
  let x = 0;
  for (const ch of str) x = (x * 31 + ch.codePointAt(0)) >>> 0;
  return `${x % 360}`;
}

function wsById() {
  return new Map((state.meta?.workspaces ?? []).map((w) => [w.id, w]));
}

function wsTag(ws) {
  if (!ws) return null;
  return h("span", { class: "ws-tag", style: { "--ws-hue": hueOf(ws.slug) }, title: ws.name }, ws.name);
}

/** With --refresh 0 nothing is collected, so age alone must not mark a workspace as stale. */
function wsState(ws) {
  return ws.collect_state === "stale" && collectInterval() === 0 ? "ok" : ws.collect_state;
}

function isWsDegraded(ws) {
  return ws && (wsState(ws) === "error" || wsState(ws) === "stale");
}

function matchesQuery(q, ...fields) {
  if (!q) return true;
  const needle = q.toLowerCase();
  return fields.some((f) => f && String(f).toLowerCase().includes(needle));
}

function errKind(kind) {
  if (!kind) return "";
  return ERROR_KIND_LABEL[kind] ?? ERROR_KIND_LABEL.unknown;
}

function errKindEl(kind, fallback = "失败") {
  return h("span", { class: `err-kind${QUOTA_KINDS.has(kind) ? " quota" : ""}`, title: kind || "" }, errKind(kind) || fallback);
}

function assigneeName(a) {
  if (!a) return "未分配";
  if (a.name) return a.name;
  return a.type === "squad" ? "Squad" : a.type === "member" ? "未知成员" : "未知 agent";
}

// ---------- health model ----------

function collectInterval() {
  return state.meta?.collect_interval_s ?? 60;
}

function allWorkspacesFailing() {
  const list = state.meta?.workspaces ?? [];
  return list.length > 0 && list.some((w) => w.collect_state === "error") && list.every((w) => w.collect_state === "error" || w.collect_state === "never");
}

/** One status for the snapshot pill: level is ok | warn | bad | idle. */
function health() {
  const m = state.meta;
  if (state.fetchError) {
    return { level: "bad", text: m ? `后端不可达 · 显示 ${ago(m.generated_at)}的数据` : "后端不可达", title: state.fetchError.message };
  }
  if (!m) return { level: "idle", text: "加载中…" };
  const interval = collectInterval();
  const at = m.generated_at;
  if (m.collector?.error) {
    return { level: "bad", text: at ? `采集失败 · 数据停在 ${ago(at)}` : "采集失败 · 尚无数据", title: absTime(at) };
  }
  if (!at) return { level: "idle", text: interval > 0 ? "尚未采集 · 首轮进行中" : "尚未采集" };
  if (allWorkspacesFailing()) return { level: "bad", text: `全部 workspace 采集失败 · ${ago(at)}`, title: absTime(at) };
  if (interval === 0) return { level: "idle", text: `只读缓存 · 快照 ${ago(at)}`, title: `--refresh 0：不采集，只读缓存\n${absTime(at)}` };
  const stale = (now() - Date.parse(at)) / 1000 > interval * 3;
  return { level: stale ? "warn" : "ok", text: `快照 ${ago(at)}${stale ? "（过期）" : ""}`, title: absTime(at) };
}

/** Global problem worth a banner, or null. Workspace-level errors stay on their chips. */
function bannerInfo() {
  const m = state.meta;
  if (!m || state.fetchError) return null;
  const c = m.collector;
  if (c?.error) {
    return {
      title: `采集失败：${errKind(c.error.kind)}`,
      message: c.error.message,
      hint: COLLECTOR_HINT[c.error.kind] ?? COLLECTOR_HINT_DEFAULT,
      facts: [
        `最近尝试 ${ago(c.last_attempt_at)}`,
        c.last_success_at ? `最近成功 ${ago(c.last_success_at)}` : "从未成功",
        m.generated_at ? `页面显示的是 ${ago(m.generated_at)}的旧数据` : null,
      ],
    };
  }
  if (allWorkspacesFailing()) {
    const first = m.workspaces.find((w) => w.error);
    return {
      title: "全部 workspace 本轮采集失败",
      message: first ? `${first.name}：${first.error.message}` : "",
      hint: COLLECTOR_HINT[first?.error?.kind] ?? COLLECTOR_HINT_DEFAULT,
      facts: ["各 workspace 的原因见下方标签（悬停查看详情）"],
    };
  }
  return null;
}

function mcpSnapshot() {
  const payload = state.mcp;
  if (!payload) return { level: "idle", text: "MCP …", title: "" };
  if (payload.absent) return { level: "idle", text: "MCP 未接入", title: "后端还没有 MCP 采集" };
  const scan = payload.generated_at;
  const coll = payload.multica_collected_at;
  const text = `MCP 快照 ${ago(coll) || "—"} · 本机扫描 ${ago(scan) || "—"}`;
  const title = `Workspace ${absTime(coll) || "从未"} · 本机扫描 ${absTime(scan) || "从未"}`;
  if (payload.ok === false) return { level: "warn", text: `MCP 读取失败 · ${text}`, title: payload.error?.message || payload.error || "" };
  return { level: "ok", text, title };
}

function skillsSnapshot() {
  const payload = state.skills;
  if (!payload) return { level: "idle", text: "Skills …", title: "" };
  if (payload.ok === false) return { level: "bad", text: "清单无效", title: payload.error?.message || "" };
  const meta = payload.meta || {};
  const sha = meta.inventory_sha ? ` ${meta.inventory_sha}` : "";
  return {
    level: "ok",
    text: `清单 ${ago(meta.inventory_updated_at) || "—"}${sha} · 扫描 ${ago(meta.drift_scanned_at) || "刚刚"}`,
    title: `清单 ${absTime(meta.inventory_updated_at) || "—"} · 扫描 ${absTime(meta.drift_scanned_at) || "—"}`,
  };
}

function mcpSources() {
  const sources = state.mcp?.meta?.sources || [];
  if (!sources.length) return [h("span", { class: "muted" }, state.mcp?.ok === false ? "数据无效" : "数据源还没有返回")];
  return sources.map((source) =>
    h(
      "span",
      { class: `src-chip state-${source.state}`, title: source.detail || (source.state === "invalid" ? "数据无效：来源内容未通过校验，请检查来源配置或重新采集。" : source.state) },
      h("span", { class: "dot" }),
      visibleLabel(source.label),
      source.detail ? h("span", { class: "chip-detail" }, source.detail) : null,
    ),
  );
}

function evidenceSourceChips() {
  const sources = state.evidence?.sources || [];
  if (!sources.length) return [h("span", { class: "muted" }, state.evidence?.ok === false ? "清单无效" : "正在读取证据清单")];
  return sources.map((source) =>
    h(
      "span",
      { class: `src-chip state-${sourceChipState(source)}`, title: source.reason || "" },
      h("span", { class: "dot" }),
      visibleLabel(source.label),
      source.reason ? h("span", { class: "chip-detail" }, reasonText(source.reason)) : null,
    ),
  );
}

function skillSources() {
  const sources = state.skills?.meta?.sources || [];
  if (!sources.length) return [h("span", { class: "muted" }, state.skills?.ok === false ? "清单无效" : "数据源还没有返回")];
  return sources.map((source) =>
    h(
      "span",
      { class: `src-chip state-${source.state}`, title: source.detail || "" },
      h("span", { class: "dot" }),
      visibleLabel(source.label),
      source.detail ? h("span", { class: "chip-detail" }, source.detail) : null,
    ),
  );
}

async function setReviewDays(days) {
  state.reviewDays = days;
  localStorage.setItem("aa.skillReviewDays", String(days));
  state.skills = await loadSkills();
  if (state.skills?.tools) {
    setSkillTools(state.skills.tools);
    if (state.route.view === "skills" && !state.route.evidence) state.route.tool = parseHash(location.hash).tool;
  }
  render();
}

function toggleSkillGroup(id) {
  if (state.expandedSkills.has(id)) state.expandedSkills.delete(id);
  else state.expandedSkills.add(id);
  render();
}

function openSkill(item, opener) {
  state.drawer = { kind: "skill", skill: item, opener: opener || document.activeElement };
  state.skillContent = new Map();
  state.skillContentReq = new Map();
  render();
  renderDrawer();
  document.querySelector("#drawer .drawer-close")?.focus();
}

async function loadSkillContent(name, path, file = "SKILL.md", cloud = null) {
  const key = skillContentKey(name, path, file);
  const token = Symbol(key);
  state.skillContentReq.set(key, token);
  state.skillContent.set(key, { state: "loading" });
  renderDrawer();
  const result = MOCK ? { state: "unavailable", message: "mock 模式没有正文接口" } : await requestSkillContent(fetch, name, path, file, cloud);
  if (state.skillContentReq.get(key) !== token) return;
  state.skillContent.set(key, result);
  if (state.drawer?.kind === "skill" && state.drawer.skill?.name === name) renderDrawer();
}

function focusSkill(name, opener, origin) {
  const item = resolveSkill(state.skills?.items, name);
  if (item) state.expandedSkills.add(item.source_class || "unknown");
  const patch = { view: "skills", section: "configure", evidence: false, focus: name };
  if (typeof origin === "string") patch.origin = origin;
  else if (state.route.focus !== name) patch.origin = "";
  const reveal = state.route.view !== "skills" || state.route.evidence || opener?.classList?.contains("queue-item");
  if (reveal) Object.assign(patch, { source: "", skillStatus: "", tool: "", custom: false, debt: false, q: "" });
  setRoute(patch);
}

function retreatFocus() {
  if (history.state?.entry === "pushed") {
    history.back();
    return;
  }
  const route = state.route;
  const origin = route.origin;
  setRoute(parentRoute(route), "replace");
  const parsed = parentRoute({ origin });
  if (parsed.view === "agents" && parsed.sel) {
    const agent = (state.agents || []).find((item) => item.id === parsed.sel);
    if (!agent) return;
    state.drawer = { kind: "agent", agent, section: "skills", opener: null, rowId: `agent-row-${agent.workspace_id}-${agent.id}` };
    renderDrawer();
    return;
  }
  if (state.route.view === "agents" && state.drawer?.kind !== "agent") {
    state.drawer = null;
    renderDrawer();
  }
}

async function retryFocus() {
  if (state.route.view === "skills") state.skills = await loadSkills();
  else if (state.route.view === "mcp") state.mcp = await loadMcp();
  focusTitleToken = "";
  render();
}

function pageFocusState() {
  const route = state.route;
  if (!route.focus || route.evidence || (route.view !== "skills" && route.view !== "mcp")) return null;
  const payload = route.view === "skills" ? state.skills : state.mcp;
  if (payload?.absent) return assessFocus({ focus: route.focus, payload: { ok: true, items: [] }, error: null, item: null });
  const failed = payload?.ok === false;
  const item = payload && !failed
    ? (route.view === "skills" ? resolveSkill(payload.items, route.focus) : resolveMcp(payload.items, route.focus))
    : null;
  return assessFocus({ focus: route.focus, payload, error: failed ? payload.error : null, item: payload && !failed ? item : undefined });
}

function focusDrawerTitle() {
  const session = state.drawer;
  const token = `${state.route.view}:${state.route.focus}`;
  const title = document.querySelector("#drawer .drawer-title");
  if (!title || !session) return;
  // The route token stays the same when the same detail is closed and opened
  // again. A new drawer object means a new entry, so the title takes focus.
  if (focusTitleToken === token && focusTitleSession === session) return;
  focusTitleToken = token;
  focusTitleSession = session;
  title.tabIndex = -1;
  setTimeout(() => {
    if (focusTitleSession !== session || !title.isConnected) return;
    title.focus({ preventScroll: true });
  }, 0);
}

function applyDeepFocus() {
  const route = state.route;
  const failure = pageFocusState();
  if (route.view === "skills" && route.focus) {
    if (failure) {
      if (state.drawer) { state.drawer = null; renderDrawer(); }
      const heading = document.querySelector("[data-focus-title]");
      if (heading) setTimeout(() => heading.focus(), 0);
      return;
    }
    const item = resolveSkill(state.skills?.items, route.focus);
    if (!item) return;
    const group = item.source_class || "unknown";
    if (!document.getElementById(skillRowId(item)) && !state.expandedSkills.has(group)) {
      state.expandedSkills.add(group);
      renderMain();
    }
    const same = state.drawer?.kind === "skill" && skillKey(state.drawer.skill) === skillKey(item);
    if (!same) {
      state.drawer = { kind: "skill", skill: item, opener: null, rowId: skillRowId(item) };
      state.skillContent = new Map();
      state.skillContentReq = new Map();
      renderDrawer();
    } else if (!state.drawer.rowId) state.drawer.rowId = skillRowId(item);
    if (!historyRestore) document.getElementById(skillRowId(item))?.scrollIntoView({ block: "nearest" });
    focusDrawerTitle();
    return;
  }
  if (route.view === "mcp" && route.focus) {
    if (failure) {
      if (state.drawer) { state.drawer = null; renderDrawer(); }
      const heading = document.querySelector("[data-focus-title]");
      if (heading) setTimeout(() => heading.focus(), 0);
      return;
    }
    const item = resolveMcp(state.mcp?.items, route.focus);
    if (!item) return;
    state.expandedMcp.add(item.source_class || "multica_only");
    const same = state.drawer?.kind === "mcp" && (state.drawer.ref === route.focus || mcpMatches(item, route.focus) || state.drawer.id === item.id);
    if (!same) {
      state.drawer = { kind: "mcp", ref: route.focus, id: item.id, rowId: mcpRowId(item), opener: null };
      renderDrawer();
    }
    if (!historyRestore) document.getElementById(mcpRowId(item))?.scrollIntoView({ block: "nearest" });
    focusDrawerTitle();
  }
}

// ---------- chrome (header) ----------

function workspaceChip(ws) {
  const active = state.route.ws === ws.slug;
  const st = wsState(ws);
  let detail = "";
  if (st === "never") detail = ws.error ? `未加载 · ${errKind(ws.error.kind)}` : "未加载";
  else if (st === "error") detail = `${errKind(ws.error?.kind) || "失败"} · ${ago(ws.last_success_at)}`;
  else if (st === "stale") detail = `过期 · ${ago(ws.last_success_at)}`;
  const title = [
    `${ws.name}（${ws.slug}）`,
    `最近成功：${absTime(ws.last_success_at) || "从未"}`,
    ws.error ? `错误：${ws.error.message}` : "",
    ws.counts ? `打开 issue ${ws.counts.open_issues} · agent ${ws.counts.agents} · runtime ${ws.counts.runtimes}` : "",
    active ? "点击取消筛选" : "点击只看此 workspace",
  ].filter(Boolean).join("\n");
  return h(
    "button",
    {
      type: "button",
      class: `ws-chip state-${st}${active ? " active" : ""}`,
      style: { "--ws-hue": hueOf(ws.slug) },
      title,
      "aria-pressed": active ? "true" : "false",
      onclick: () => setRoute({ ws: active ? "" : ws.slug }),
    },
    h("span", { class: "dot" }),
    ws.name,
    detail ? h("span", { class: "chip-detail" }, detail) : null,
  );
}

function renderChrome() {
  document.querySelectorAll(".tab").forEach((t) => {
    const active = t.dataset.view === navGroup(state.route);
    t.classList.toggle("active", active);
    t.setAttribute("aria-current", active ? "page" : "false");
    t.href = formatHash(applyPatch(state.route, {
      view: t.dataset.view === "running" ? "agents" : t.dataset.view,
      section: "", planPage: "", planMode: false,
    }));
  });
  document.title = `${({ issues: "收件箱", running: "运行监控", configure: "配置管理", map: "地图", settings: "设置" })[navGroup(state.route)] || "Agent Atlas"} · Agent Atlas`;
  renderSubnav();
  const total = state.meta ? currentDecide().summary.total : 0;
  const acm = acmWorkspace();
  const inbox = inboxBadgeModel({
    acm,
    total,
    // A fetch error after a successful snapshot is a failed refresh. The model
    // keeps that count; "?" is only when ACM Lab has never been collected.
    unavailable: !state.meta || Boolean(state.fetchError),
    stateName: acm ? wsState(acm) : "",
    ageLabel: acm?.last_success_at ? ago(acm.last_success_at) : "",
  });
  for (const badge of [document.getElementById("issues-badge"), document.getElementById("decide-badge")].filter(Boolean)) {
    badge.hidden = inbox.hidden;
    badge.textContent = inbox.text;
    badge.className = `tab-badge tone-${inbox.tone}${inbox.stale ? " is-stale" : ""}`;
    badge.title = inbox.title;
    badge.setAttribute("aria-label", inbox.title);
  }
  const mcpBadge = document.getElementById("mcp-badge");
  if (mcpBadge) {
    const tone = !state.mcp || state.mcp.absent ? "unknown" : mcpBadgeTone(state.mcp);
    const total = mcpBadgeOf(state.mcp);
    const title = !state.mcp || state.mcp.absent ? "MCP 尚未接入，数量未知" : mcpBadgeTitle(state.mcp);
    mcpBadge.hidden = tone === "none" || (!total && tone !== "unknown" && state.mcp?.ok !== false);
    mcpBadge.textContent = state.mcp?.ok === false && !state.mcp.absent ? "!" : tone === "unknown" ? "?" : total ? String(total) : "";
    mcpBadge.className = `tab-badge${tone === "bad" ? " tone-bad" : tone === "unknown" ? " tone-unknown" : ""}`;
    mcpBadge.title = title;
    mcpBadge.setAttribute("aria-label", title);
  }
  const skillsBadge = document.getElementById("skills-badge");
  if (skillsBadge) {
    const total = badgeOf(state.skills);
    const unknown = !state.skills || state.skills.ok === false;
    skillsBadge.className = `tab-badge tone-${unknown ? "unknown" : "warn"}`;
    skillsBadge.hidden = !unknown && total === 0;
    skillsBadge.textContent = unknown ? "?" : total ? String(total) : "";
    skillsBadge.title = unknown ? "Skills 数据未知，尚未读取或读取失败" : total ? `Skills 待处理 ${total} 条，基线债不计入` : "";
  }
  const hooksBadge = document.getElementById("hooks-badge");
  if (hooksBadge) {
    const failed = (state.hooks?.sources || []).filter((source) => source.error || source.collection_state === "invalid" || source.collection_state === "unavailable");
    const unknown = !state.hooks || state.hooks.ok === false;
    hooksBadge.className = `tab-badge tone-${unknown ? "unknown" : "warn"}`;
    hooksBadge.hidden = !unknown && failed.length === 0;
    hooksBadge.textContent = unknown ? "?" : failed.length ? String(failed.length) : "";
    hooksBadge.title = unknown ? "hooks 还没读到" : failed.length ? `hooks 有 ${failed.length} 个来源读不完整` : "";
  }

  const hs = health();
  const snap = document.getElementById("snapshot");
  const skillsHead = state.route.view === "skills" ? skillsSnapshot() : null;
  const mcpHead = state.route.view === "mcp" ? mcpSnapshot() : null;
  const planHead = state.route.view === "agents" && state.route.planPage === "list" ? planSnapshot() : null;
  const diffHead = state.route.view === "agents" && state.route.kind === "diff" && !state.route.planPage ? diffSnapshot() : null;
  const pageHead = skillsHead || mcpHead || planHead || diffHead;
  snap.className = `snapshot ${pageHead?.level || hs.level}`;
  snap.title = pageHead?.title || hs.title || "";
  snap.replaceChildren(h("span", { class: "dot" }), pageHead?.text || hs.text);
  if (MOCK) snap.append(h("span", { class: "mock" }, MOCK_SCENARIO ? `mock:${MOCK_SCENARIO}` : "mock"));

  const b = bannerInfo();
  const banner = document.getElementById("banner");
  banner.hidden = !b;
  if (b) {
    banner.replaceChildren(
      ...[
        h("div", { class: "banner-title" }, `全局 · ${b.title}`),
        b.message ? h("code", { class: "banner-msg" }, publicError(b.message)) : null,
        h("div", { class: "banner-hint" }, b.hint),
        h("div", { class: "banner-facts" }, b.facts.filter(Boolean).join(" · ")),
      ].filter(Boolean),
    );
  }

  const healthEl = document.getElementById("health");
  const chrome = filterChrome(state.route.view, state.route.kind);
  healthEl.dataset.filterChrome = chrome;
  if (chrome === "skills") {
    healthEl.hidden = false;
    healthEl.setAttribute("aria-label", state.route.evidence ? "证据清单范围" : "Skills 清单范围");
    healthEl.replaceChildren(h("p", { class: "scope-note" }, state.route.evidence ? EVIDENCE_SCOPE : scopeNote("skills")), ...(state.route.evidence ? evidenceSourceChips() : skillSources()));
  } else if (chrome === "hooks") {
    healthEl.hidden = false;
    healthEl.setAttribute("aria-label", "hooks 范围");
    healthEl.replaceChildren(h("p", { class: "scope-note" }, scopeNote("hooks")));
  } else if (chrome === "mcp") {
    healthEl.hidden = false;
    healthEl.setAttribute("aria-label", "MCP 范围");
    healthEl.replaceChildren(h("p", { class: "scope-note" }, scopeNote("mcp")), ...mcpSources());
  } else if (chrome === "decide") {
    healthEl.hidden = false;
    healthEl.setAttribute("aria-label", "待批准范围");
    healthEl.replaceChildren(h("p", { class: "scope-note" }, scopeNote("decide")));
  } else if (chrome === "diff") {
    healthEl.hidden = false;
    healthEl.setAttribute("aria-label", "对账范围");
    healthEl.replaceChildren(h("p", { class: "scope-note" }, scopeNote("diff")));
  } else if (chrome === "shared") {
    healthEl.hidden = false;
    healthEl.setAttribute("aria-label", "Workspace 筛选");
    const slug = state.route.ws;
    healthEl.replaceChildren(
      ...workspaceFilterBar(h, {
        workspaces: state.meta?.workspaces ?? [],
        activeSlug: slug,
        chip: workspaceChip,
        onClear: () => setRoute({ ws: "" }),
      }),
    );
  } else if (state.route.view === "metrics") {
    healthEl.hidden = false;
    healthEl.setAttribute("aria-label", "运行指标范围");
    healthEl.replaceChildren(h("p", { class: "scope-note" }, metricsScopeNote(state.runMetrics, state.route, {
      agents: state.agents,
      runtimes: state.runtimes,
      workspaces: state.meta?.workspaces,
      issues: state.issues,
    })));
  } else {
    healthEl.hidden = false;
    healthEl.setAttribute("aria-label", "页面范围");
    healthEl.replaceChildren(h("p", { class: "scope-note" }, state.route.view === "map" ? "范围：ACM Lab" : "范围：全部来源"));
  }
}

function chromeHeight() {
  const topbar = document.querySelector(".topbar");
  const subnav = document.getElementById("subnav");
  return (topbar ? topbar.offsetHeight : 0) + (subnav && !subnav.hidden ? subnav.offsetHeight : 0);
}

/** Measure the primary bar and pin secondary nav, table heads, and plan scope under it. */
function syncChromeOffsets() {
  const topbarH = document.querySelector(".topbar")?.offsetHeight || 0;
  const subnav = document.getElementById("subnav");
  const subnavH = subnav && !subnav.hidden ? subnav.offsetHeight : 0;
  const chrome = topbarH + subnavH;
  const root = document.documentElement;
  root.style.setProperty("--topbar-h", `${topbarH}px`);
  root.style.setProperty("--subnav-h", `${subnavH}px`);
  root.style.setProperty("--chrome-h", `${chrome}px`);
  const main = document.getElementById("main");
  if (!main) return;
  for (const wrap of main.querySelectorAll(".table-wrap")) {
    const overlap = Math.max(0, Math.ceil(chrome - wrap.getBoundingClientRect().top));
    wrap.style.setProperty("--head-stick", `${overlap}px`);
  }
}

function renderSubnav() {
  const group = navGroup(state.route);
  const links = group === "issues" ? [["#/decide", "待批准", "decide-badge"], ["#/issues", "全部事项"]]
    : group === "running" ? [["#/running", "Agent 状态"], ["#/running/usage", "用量与额度"], ["#/running/runs", "最近运行"], ["#/running/metrics", "运行指标"], ["#/running/schedules", "定时任务"], ["#/running/health", "服务健康"]]
    : group === "configure" ? [["#/configure/agents", COPY.agent], ["#/configure/skills", "skills", "skills-badge"], ["#/configure/mcp", "MCP", "mcp-badge"], ["#/configure/hooks", "hooks", "hooks-badge"], ["#/configure/runtime", COPY.runtime]] : [];
  const current = formatHash({ ...state.route, ws: "", q: "" }).split("?")[0];
  const el = document.getElementById("subnav");
  el.hidden = !links.length;
  if (el.dataset.group !== group) {
    el.dataset.group = group;
    el.replaceChildren(...links.map(([href, label, id]) => h("a", {
      href, "data-path": href,
    }, label, id ? h("span", { id, class: "tab-badge", hidden: true }) : null)));
  }
  el.querySelectorAll("a").forEach(link => {
    const path = link.dataset.path;
    const target = parseHash(path);
    const metrics = target.view === "metrics" ? { win: state.route.win, mws: state.route.mws, magent: state.route.magent, mrt: state.route.mrt, missue: state.route.missue } : {};
    link.href = formatHash({ ...target, ...metrics, ws: state.route.ws, q: state.route.q });
    link.classList.toggle("active", current === path);
    link.setAttribute("aria-current", current === path ? "page" : "false");
  });
  bindSubnavScroll(el);
  requestAnimationFrame(() => syncSubnav(el));
}

function bindSubnavScroll(el) {
  if (!el || el.dataset.scrollBound === "1") return;
  el.dataset.scrollBound = "1";
  el.addEventListener("scroll", () => syncSubnav(el, false), { passive: true });
  window.addEventListener("resize", () => syncSubnav(el));
}

function syncSubnav(el, center = true) {
  if (!el || el.hidden) return;
  const narrow = window.matchMedia("(max-width: 760px)").matches;
  const active = el.querySelector("a.active");
  if (center && narrow && active) active.scrollIntoView({ inline: "center", block: "nearest" });
  const overflowEnd = el.scrollWidth - el.clientWidth - el.scrollLeft > 2;
  el.classList.toggle("subnav-overflow-end", overflowEnd);
}

function renderContainer() {
  const view = state.route.view;
  if (view === "settings") return [h("h2", null, "设置"), h("p", null, "看板每 15 秒检查快照；停滞阈值可在「收件箱」调整。"), h("p", { class: "muted" }, "数据源状态见顶栏。更多本地偏好设置尚未接入。")];
  if (view === "runs") {
    const ws = wsById();
    const rows = recentRuns(state.issues, state.meta?.workspaces, state.route, matchesQuery);
    return [h("h2", null, "最近运行"), h("p", { class: "muted" }, "每个 issue 只显示最近一次；不是完整日志。时间为 UTC+8。"),
      ...rows.map(it => h("div", { class: "toolbar" }, h("span", null, `${ws.get(it.workspace_id)?.name || "未知 workspace"} · ${it.identifier} · ${it.title} · ${it.latest_run.agent_name || "未知 agent"} · ${absTime(it.latest_run.created_at || it.latest_run.started_at) || "未知时间"} UTC+8 · ${RUN_STATUS_LABEL[it.latest_run.status] || it.latest_run.status}`), it.url ? extLink(`${it.url}/runs`, null, "运行历史 ↗") : null, h("button", { type: "button", onclick: () => openDrawer(it) }, "查看缓存"))),
      !rows.length ? h("p", { class: "muted" }, "当前缓存没有匹配的运行记录；不代表没有运行。") : null];
  }
  return [h("h2", null, view === "schedules" ? "定时任务" : "服务健康"), h("p", { class: "decide-note", role: "status" }, "未接入：尚无此视图的数据来源。")];
}

// ---------- issues view ----------

function acmWorkspace() {
  return pickAcmLab(state.meta?.workspaces ?? []) || state.layerReport?.workspace || null;
}

function layersReady() {
  if (MOCK) return layerAvailability(state.issues, acmWorkspace()?.id) === "ready";
  return availabilityFromReport(state.layerReport) === "ready";
}

function layerCounts() {
  if (!layersReady()) return null;
  if (MOCK) return aggregateLayers(state.issues, acmWorkspace().id);
  return modelFromReport(state.layerReport);
}

function issueCard(it, ws, cls) {
  const run = it.latest_run;
  const degraded = isWsDegraded(ws);
  const failedLine =
    (run?.status === "failed" || run?.delivery_anomaly)
      ? h("div", { class: "card-error", title: run.error_summary || "" }, errKindEl(run.error_kind, run.delivery_anomaly ? "交付异常" : "失败"), " ", run.error_summary || "")
      : null;
  const context = [it.project?.title, it.parent_identifier ? `↑ ${it.parent_identifier}` : null].filter(Boolean).join(" · ");

  const acm = acmWorkspace();
  const layer = issueLayer(it);
  const showBar = Boolean(acm && it.workspace_id === acm.id && layer);
  return h(
    "article",
    {
      class: `card${degraded ? " is-stale" : ""}`,
      tabindex: "0",
      onclick: (e) => {
        if (e.target.closest("a, button")) return;
        openDrawer(it, e.currentTarget);
      },
    },
    h(
      "div",
      { class: "card-head" },
      wsTag(ws),
      h("span", { class: "ident" }, it.identifier),
      h("span", { class: "status" }, STATUS_LABEL[it.status] ?? it.status),
      showBar ? layerBar(h, layer) : null,
    ),
    extLink(it.url, { class: "card-title", title: it.url ? "打开来源" : "无法生成链接" }, it.title),
    context ? h("div", { class: "card-context" }, context) : null,
    failedLine,
    h(
      "div",
      { class: "card-foot" },
      h("span", { class: "who" }, assigneeName(it.assignee)),
      run
        ? h("button", { type: "button", class: "runs-btn", title: "查看运行历史", onclick: (e) => openDrawer(it, e.currentTarget) }, "运行记录")
        : h("span", { class: "runs-none", title: "后端只缓存最近 14 天的 run" }, "14 天无 run"),
      h(
        "span",
        { class: "when", title: `最后活动 ${absTime(it.last_activity_at)}` },
        (cls.lane === "failed" || cls.lane === "delivery_anomaly") && run?.completed_at ? `结束于 ${ago(run.completed_at)}` : ago(it.last_activity_at),
      ),
    ),
    cls.tags.length
      ? h(
          "div",
          { class: "tags" },
          cls.tags.map(([k, t]) => h("span", { class: `tag ${k}` }, t)),
        )
      : null,
  );
}

function laneBody(id, entries) {
  const expanded = state.expandedLanes.has(id);
  const shown = expanded ? entries : entries.slice(0, LANE_LIMIT);
  const rest = entries.length - shown.length;
  const toggle = (on) => () => {
    if (on) state.expandedLanes.add(id);
    else state.expandedLanes.delete(id);
    renderMain();
    if (!on) {
      const head = document.querySelector(`.lane-${id} .lane-head`);
      const offset = head ? head.getBoundingClientRect().top - chromeHeight() - 8 : 0;
      if (offset < 0) window.scrollBy(0, offset);
    }
  };
  return h(
    "div",
    { class: "lane-body" },
    shown.map((e) => issueCard(e.it, e.ws, e.cls)),
    rest > 0
      ? h("button", { type: "button", class: "lane-more", onclick: toggle(true) }, `显示其余 ${rest} 条`)
      : expanded && entries.length > LANE_LIMIT
        ? h("button", { type: "button", class: "lane-more", onclick: toggle(false) }, `收起到 ${LANE_LIMIT} 条`)
        : null,
  );
}

function layerField(ready) {
  const pending = "层属性还没建或还没回填";
  const options = [
    ["", "全部"],
    ["l5", "L5 感知与决策"],
    ["l4", "L4 协作"],
    ["l3", "L3 能力"],
    ["l2", "L2 执行"],
    ["l1", "L1 资源"],
    ["outside", "不在地图"],
    ["unassigned", "未归层"],
  ];
  return h(
    "label",
    { class: `field${ready ? "" : " is-pending"}`, title: ready ? "按层筛选 ACM Lab" : pending },
    "层",
    h(
      "select",
      {
        disabled: !ready,
        onchange: (e) => setRoute({ layer: e.target.value }),
      },
      options.map(([value, label]) => h("option", { value, selected: state.route.layer === value }, label)),
    ),
  );
}

function matchField(ready) {
  const pending = "层属性还没建或还没回填";
  const btn = (match, label) =>
    h("button", {
      type: "button",
      disabled: !ready,
      class: state.route.match === match ? "active" : "",
      onclick: () => ready && setRoute({ match }),
    }, label);
  return h(
    "div",
    { class: `seg${ready ? "" : " is-pending"}`, role: "group", "aria-label": "层匹配", title: ready ? "按涉及层时，主层或涉及层命中都算" : pending },
    btn("primary", "按主层"),
    btn("involved", "按涉及层"),
  );
}

function renderIssues() {
  const wsMap = wsById();
  const { ws: wsSlug, q } = state.route;
  const staleMs = state.staleDays * 86400_000;
  const summary = scopedAttentionSummary(state.fetchError ? null : state.meta, state.issues, now(), staleMs, wsSlug);
  const lanes = Object.fromEntries(LANES.map((l) => [l.id, []]));
  const others = new Map();

  const ready = layersReady();
  const layerOn = ready && state.route.layer;
  const acm = acmWorkspace();
  for (const it of state.issues) {
    const ws = wsMap.get(it.workspace_id);
    if (wsSlug && ws?.slug !== wsSlug) continue;
    if (layerOn) {
      if (it.workspace_id !== acm?.id) continue;
      if (!matchesLayer(it, state.route.layer, state.route.match)) continue;
    }
    if (!matchesQuery(q, it.identifier, it.title, it.assignee?.name, it.latest_run?.agent_name, ws?.name, it.project?.title, it.parent_identifier)) continue;
    const cls = classifyIssue(it, now(), staleMs);
    if (cls.lane) lanes[cls.lane].push({ it, ws, cls });
    else if (!CLOSED_CATEGORIES.has(it.status_category)) others.set(it.status, (others.get(it.status) ?? 0) + 1);
  }
  const othersTotal = [...others.values()].reduce((a, b) => a + b, 0);
  const othersDetail = [...others].sort((a, b) => b[1] - a[1]).map(([s, n]) => `${STATUS_LABEL[s] ?? s} ${n}`).join(" · ");

  const sortKey = (e) =>
    Date.parse((["failed", "delivery_anomaly"].includes(e.cls.lane) && e.it.latest_run?.completed_at) || e.it.last_activity_at || 0);
  for (const id in lanes) lanes[id].sort((a, b) => sortKey(b) - sortKey(a));
  lanes.stale.reverse();

  const toolbar = h(
    "div",
    { class: "toolbar" },
    h(
      "label",
      { class: "filter" },
      "停滞阈值",
      h(
        "select",
        {
          onchange: (e) => {
            state.staleDays = Number(e.target.value);
            localStorage.setItem("mb.staleDays", String(state.staleDays));
            render();
          },
        },
        STALE_DAY_OPTIONS.map((d) => h("option", { value: d, selected: d === state.staleDays }, `${d} 天`)),
      ),
    ),
    layerField(ready),
    matchField(ready),
  );

  const board = h(
    "div",
    { class: "lanes" },
    LANES.map((l) =>
      h(
        "section",
        { class: `lane lane-${l.id}`, "aria-label": l.title },
        h(
          "header",
          { class: "lane-head", title: l.hint },
          h("span", { class: "lane-title" }, l.title),
          h("span", { class: "count", title: "已知事项数量；来源缺失时总数未知" }, summary.incomplete ? (lanes[l.id].length ? `${lanes[l.id].length} · ?` : "?") : lanes[l.id].length),
        ),
        lanes[l.id].length ? laneBody(l.id, lanes[l.id]) : h("div", { class: "empty" }, summary.incomplete ? "未知（来源不全）" : "无"),
      ),
    ),
  );

  return [h("div", { class: "queue-heading" }, h("h2", null, "全部事项"),
    h("p", { class: "muted" }, `当前 ${currentScopeLabel(state.meta?.workspaces, wsSlug)} ${Object.values(lanes).reduce((n, rows) => n + rows.length, 0)} 条${wsSlug ? "" : ` · 范围：全部 ${state.meta?.workspaces?.length || 0} 个 workspace`}`),
    h("a", { href: "#/decide" }, "待批准 →"),
    h("span", { class: "muted" }, othersTotal ? `另有 ${othersTotal} 条打开 issue 不在关注范围（${othersDetail}）` : "所有打开 issue 都在关注范围内")),
    sourceNotice((state.meta?.workspaces || []).filter(ws => !wsSlug || ws.slug === wsSlug), summary.count),
    toolbar, board];
}

// ---------- runs drawer ----------

async function openDrawer(it, opener) {
  const token = {};
  state.drawer = { it, token, loading: true, items: null, error: null, notFound: false, opener: opener || document.activeElement };
  renderDrawer();
  try {
    const res = await getRuns(it);
    if (state.drawer?.token !== token) return;
    state.drawer = { ...state.drawer, loading: false, items: res.items ?? [] };
  } catch (err) {
    if (state.drawer?.token !== token) return;
    state.drawer = { ...state.drawer, loading: false, notFound: err.status === 404, error: err.status === 404 ? null : String(err.message || err) };
  }
  renderDrawer();
}

function focusAfterClose(saved) {
  const planAgent = saved.kind === "plan" ? saved.row?.agent_id : "";
  const fresh = planAgent ? document.getElementById(`plan-row-${planAgent}`) : saved.rowId ? document.getElementById(saved.rowId) : null;
  if (fresh) {
    fresh.focus();
    return;
  }
  if (saved.opener?.isConnected) {
    saved.opener?.focus();
    return;
  }
  const main = document.getElementById("main");
  const fallback = main?.querySelector("button, a[href], input, select, [tabindex='0']");
  (fallback || document.getElementById("search"))?.focus();
}

function closeDrawer() {
  if (!state.drawer) return;
  const saved = state.drawer;
  const refreshMain = saved.kind === "skill" || saved.kind === "plan" || saved.kind === "agent" || saved.kind === "bot" || saved.kind === "mcp";
  state.drawer = null;
  state.skillContent = new Map();
  state.skillContentReq = new Map();
  renderDrawer();
  if (refreshMain) renderMain();
  focusAfterClose(saved);
  setTimeout(() => focusAfterClose(saved), 0);
}

function openRecordDrawer(kind, record, opener) {
  const rowId = kind === "agent" ? `agent-row-${record.workspace_id}-${record.id}` : `bot-row-${record.id}`;
  state.drawer = {
    kind,
    agent: kind === "agent" ? record : null,
    bot: kind === "bot" ? record : null,
    section: "brief",
    rowId,
    opener: opener || document.activeElement,
  };
  render();
  renderDrawer();
  document.querySelector("#drawer .drawer-close")?.focus();
}

function runRow(r) {
  const cls = r.delivery_anomaly || r.status === "failed" ? "bad" : r.status === "running" ? "run" : QUEUED_RUN.has(r.status) ? "muted" : r.status === "completed" ? "ok" : "muted";
  return h(
    "li",
    { class: "run-row" },
    h(
      "div",
      { class: "run-line" },
      h("span", { class: `tag ${cls}` }, r.delivery_anomaly ? "交付异常 · completed" : RUN_STATUS_LABEL[r.status] ?? r.status),
      h("span", { class: "run-agent" }, r.agent_name ?? "未知 agent"),
      h("span", { class: "muted", title: `开始 ${absTime(r.started_at)}\n结束 ${absTime(r.completed_at)}` }, ago(r.completed_at ?? r.started_at)),
      r.started_at && r.completed_at ? h("span", { class: "muted" }, `· ${duration(r.started_at, r.completed_at)}`) : null,
    ),
    r.status === "failed" || r.error_kind || r.delivery_anomaly
      ? h("div", { class: "run-error" }, errKindEl(r.error_kind, r.delivery_anomaly ? "交付异常" : "失败"), " ", r.error_summary || "",
          r.request_id ? ` · request ID ${r.request_id}` : "", r.model ? ` · ${r.model}` : "",
          r.delivery_anomaly ? ` · run ${r.task_id} · runtime ${r.runtime_id || "未知"}` : "")
      : null,
  );
}

function renderDrawer() {
  const el = document.getElementById("drawer");
  const d = state.drawer;
  el.hidden = !d;
  const drawerLabel = { skill: "skill 详情", plan: "计划行详情", agent: "agent 详情", bot: "bot 详情", "mcp": "MCP server 详情" };
  el.setAttribute("aria-label", drawerLabel[d?.kind] || "issue 详情");
  document.body.classList.toggle("drawer-open", !!d);
  if (!d) {
    el.replaceChildren();
    return;
  }
  if (d.kind === "agent") {
    const row = agentRows().find((item) => item.a.id === d.agent.id && item.a.workspace_id === d.agent.workspace_id);
    el.replaceChildren(
      ...renderAgentDrawer(
        h,
        {
          closeDrawer,
          copy: copyText,
          setSection: (section) => {
            if (!state.drawer || state.drawer.kind !== "agent") return;
            state.drawer = { ...state.drawer, section };
            renderDrawer();
            document.querySelector("#drawer .drawer-tabs button.active")?.focus();
          },
          wsTag: wsTag(row?.ws),
          extLink,
          provider: row ? providerOf(row) : "",
          recentWindowH: state.recentWindowH,
          ago,
          errKind,
          gitSource: gitAgent(d.agent),
          focusSkill,
          originOf: agentOrigin,
        },
        state.drawer,
      ),
    );
    return;
  }
  if (d.kind === "bot") {
    const names = new Map((state.bots?.items || []).map((bot) => [bot.id, bot.name || bot.id]));
    el.replaceChildren(
      ...renderBotDrawer(
        h,
        {
          closeDrawer,
          copy: copyText,
          delivery: state.bots?.delivery,
          memberName: (id) => names.get(id) || id,
          gitSource: gitBot(d.bot),
        },
        state.drawer,
      ),
    );
    return;
  }
  if (d.kind === "skill") {
    if (d.skill?.export) {
      const current = state.skills?.items?.find(item => skillKey(item) === skillKey(d.skill));
      d.skill = current || { ...d.skill, status_label: "导出清单不可用，请刷新来源", export: {
        ...d.skill.export, state: "bad", files: d.skill.export.files.map(file => ({
          ...file, state: "denied", message: "清单不可用，无法校验",
        })),
      } };
    }
    const scrollTop = el.scrollTop;
    const opened = new Set([...el.querySelectorAll("details[data-skill-detail][open]")].map(node => node.dataset.skillDetail));
    el.replaceChildren(...renderSkillDrawer({ ...atlasCtx(), closeDrawer }, d.skill));
    for (const node of el.querySelectorAll("details[data-skill-detail]")) node.open = opened.has(node.dataset.skillDetail);
    el.scrollTop = scrollTop;
    return;
  }
  if (d.kind === "plan") {
    el.replaceChildren(...renderPlanDrawer(h, { ...planActions(), closeDrawer }, d.row));
    return;
  }
  if (d.kind === "mcp") {
    const item = (state.mcp?.items || []).find((row) => (d.ref && mcpMatches(row, d.ref)) || row.id === d.id);
    if (!item) {
      // id 消失（如后端重启后盐变了）：关闭抽屉，焦点回到表格顶部
      state.drawer = null;
      renderDrawer();
      document.querySelector(".table-wrap")?.focus();
      return;
    }
    el.replaceChildren(...renderMcpDrawer({ ...mcpCtx(), closeDrawer, linkedSkills: skillsForMcp(item, state.agents) }, item));
    return;
  }
  if (!d.opener) d.opener = document.activeElement;
  const ws = wsById().get(d.it.workspace_id);
  const layer = issueLayer(d.it);
  let body;
  if (d.loading) body = h("div", { class: "empty loading", "aria-busy": "true" }, "加载中…");
  else if (d.error) body = h("div", { class: "empty bad-n" }, `加载失败：${d.error}`);
  else if (d.notFound || !d.items.length) body = h("div", { class: "empty" }, "14 天内没有 run");
  else body = h("ol", { class: "runs" }, d.items.map(runRow));

  const close = h("button", { type: "button", class: "drawer-close", "aria-label": "关闭", onclick: closeDrawer }, "×");
  el.replaceChildren(
    ...[
      h(
        "header",
        { class: "drawer-head" },
        h(
          "div",
          { class: "card-head" },
          wsTag(ws),
          h("span", { class: "ident" }, d.it.identifier),
          h("span", { class: "status" }, STATUS_LABEL[d.it.status] ?? d.it.status),
          layer?.governance ? h("span", { class: "tag warn" }, "治理") : null,
        ),
        close,
      ),
      h("h2", { class: "drawer-title" }, d.it.title),
      d.it.url ? extLink(d.it.url, { class: "drawer-link" }, "打开来源 ↗") : null,
      h(
        "p",
        { class: "muted" },
        `${assigneeName(d.it.assignee)}${d.it.parent_identifier ? ` · 父 ${d.it.parent_identifier}` : ""} · 最后活动 ${ago(d.it.last_activity_at)}`,
      ),
      ...drawerLayer(atlasCtx(), d.it),
      h("div", { class: "drawer-sub" }, "运行记录（缓存只保留最近 14 天，最多 20 次）"),
      body,
      drawerCommands(atlasCtx(), d.it),
    ].filter(Boolean),
  );
  close.focus();
}

function fixturePlans() {
  if (!state.planAnchor) state.planAnchor = Date.now();
  return planCatalog(state.route.planFix, state.planAnchor);
}

function planSnapshot() {
  const plans = plansForPage();
  const latest = plans.slice().sort((a, b) => Date.parse(b.generated_at || 0) - Date.parse(a.generated_at || 0))[0];
  const incomplete = !MOCK && state.planListComplete === false;
  return {
    level: incomplete ? "warn" : "idle",
    text: latest?.generated_at ? `计划目录 · 最近一份 ${ago(latest.generated_at)}` : "计划目录 · 空",
    title: MOCK ? "fixture 计划目录，未接真实接口" : incomplete ? "计划目录不完整" : "计划目录",
  };
}

function plansForPage() {
  if (MOCK) return fixturePlans();
  return state.planList || [];
}

function detailPlan(id) {
  if (MOCK) return findPlan(fixturePlans(), id);
  return state.planDetails.get(id) || null;
}

function ensurePlans() {
  if (MOCK) return;
  void planReads.sync(state.route);
}

async function copyText(text) {
  const ok = await copyWithFallback(text);
  if (!ok) throw new Error("copy failed");
  return true;
}

function planActions() {
  if (!state.planAnchor) state.planAnchor = Date.now();
  return {
    nowMs: Date.now(),
    ago,
    route: state.route,
    setRoute,
    copy: copyText,
    leave: (event) => follow(event, { view: "agents", planPage: "", planMode: false, planId: "", fromPlan: "", sel: "", rt: "", model: "omit", effort: "omit", tier: "omit", bucket: "", planFix: "" }),
    openList: (event) => follow(event, { planPage: "list", planMode: false, planId: "", fromPlan: "" }),
    backToSelect: (event) => follow(event, { planPage: "", planMode: true, planId: "", fromPlan: "" }),
    openPlan: (id) => setRoute({ planPage: "review", planId: id, planMode: false, bucket: "", fromPlan: "" }),
    toggleRaw: () => {
      state.planRaw = !state.planRaw;
      render();
    },
    rawOpen: state.planRaw,
    regenerate: (plan) => {
      const target = composeTarget(plan);
      setRoute({
        planPage: "new",
        planMode: false,
        planId: "",
        fromPlan: plan.plan_id || "",
        sel: target.agents.map((agent) => agent.id).filter(Boolean).join(","),
        rt: target.runtime?.id || "",
        model: target.model,
        effort: target.effort,
        tier: target.tier,
      });
    },
    openRow: (row, opener) => {
      state.drawer = { kind: "plan", row, opener: opener || document.activeElement };
      render();
      renderDrawer();
      document.querySelector("#drawer .drawer-close")?.focus();
    },
    closeDrawer,
    drawerAgentId: state.drawer?.kind === "plan" ? state.drawer.row.agent_id : "",
    agentById: new Map(state.agents.map((agent) => [agent.id, agent])),
    snapshotAge: state.meta?.generated_at ? ago(state.meta.generated_at) : "未知",
    plans: plansForPage(),
    planLoading: planViewLoading(),
    planError: planViewError(),
    planComplete: MOCK ? undefined : state.planListComplete,
    directoryError: MOCK ? null : state.planDirectoryError,
    ...(MOCK ? {} : { serverIdentity: state.meta ? state.meta.server_identity ?? null : null }),
  };
}

function planViewLoading() {
  if (MOCK) return false;
  if (state.route.planPage === "list") return !state.planListLoaded && !state.planListError;
  if (state.route.planPage === "review") {
    const id = state.route.planId;
    return !state.planDetails.has(id) && !state.planDetailErrors.has(id);
  }
  return false;
}

function planViewError() {
  if (MOCK) return "";
  if (state.route.planPage === "list") return state.planListError || "";
  if (state.route.planPage === "review") return state.planDetailErrors.get(state.route.planId) || "";
  return "";
}

function selectedAgentRecords() {
  const byId = new Map(agentRows().map((row) => [row.a.id, row]));
  return parseSel(state.route.sel).map((id) => {
    const row = byId.get(id);
    if (!row) return { id, name: id, missing: true, archived: false };
    return {
      id,
      name: row.a.name,
      workspace_id: row.a.workspace_id,
      workspace_name: row.ws?.name || row.a.workspace_id,
      archived: !!row.a.archived,
    };
  });
}

function composeView() {
  if (state.route.fromPlan) {
    const plan = detailPlan(state.route.fromPlan);
    if (!plan) {
      const failed = MOCK || state.planDetailErrors.has(state.route.fromPlan);
      return {
        selected: [],
        allow: [],
        runtimes: state.runtimes,
        restoreErrors: [failed ? `找不到计划 ${state.route.fromPlan}，没有清空成一份新计划。` : "正在读取原计划，没有清空成一份新计划。"],
      };
    }
    if (!hashOk(plan)) {
      return {
        selected: [],
        allow: [],
        runtimes: state.runtimes,
        restoreErrors: ["内容与 hash 不符，没有用它重新生成。"],
      };
    }
    const target = composeTarget(plan);
    const runtimes = target.runtime?.id && !state.runtimes.some((item) => item.id === target.runtime.id)
      ? [...state.runtimes, target.runtime]
      : state.runtimes;
    return { selected: target.agents, allow: target.allow, runtimes, restoreErrors: target.errors };
  }
  const selected = selectedAgentRecords();
  const missing = selected.filter((agent) => agent.missing);
  return {
    selected,
    allow: workspaceAllowList(selected),
    runtimes: state.runtimes,
    restoreErrors: missing.length
      ? [`快照里没有这些 agent 的 workspace：${missing.map((agent) => agent.name).join("、")}。没有改成空 workspace。`]
      : [],
  };
}

function renderPlanPage() {
  const ctx = planActions();
  if (state.route.planPage === "new") return renderPlanNew(h, { ...ctx, ...composeView() });
  if (state.route.planPage === "review") return renderPlanReview(h, { ...ctx, plan: detailPlan(state.route.planId) });
  return renderPlanList(h, ctx);
}

function exitPlanSelect() {
  setRoute({ planMode: false, sel: "" });
}

/** One page-level source warning; row-specific failures remain in their own cells. */
function sourceNotice(workspaces, count) {
  const bad = workspaces.filter(ws => isWsDegraded(ws) || !ws.counts || !["ok", "stale"].includes(wsState(ws)));
  if (!bad.length) return null;
  const times = bad.map(ws => ws.last_success_at).filter(Boolean).sort();
  return h("details", { class: "decide-note", role: "status" },
    h("summary", null, h("strong", null, `缓存 ${count} 条 · ${bad.length} 个来源异常`),
      h("small", null, ` · 最后成功 ${times.length ? absTime(times.at(-1)) : "从未成功"}`)),
    ...bad.map(ws => h("div", null, h("small", null, `${ws.name} · ${absTime(ws.last_success_at) || "从未成功"}`))));
}

// ---------- agents view ----------

function runtimeIndex() {
  return new Map(state.runtimes.map((r) => [`${r.workspace_id}:${r.id}`, r]));
}

function agentRows() {
  const rtMap = runtimeIndex();
  const wsMap = wsById();
  return state.agents.map((a) => ({
    a,
    ws: wsMap.get(a.workspace_id),
    rt: a.runtime_id ? rtMap.get(`${a.workspace_id}:${a.runtime_id}`) ?? null : null,
  }));
}

function providerOf({ a, rt }) {
  return rt?.provider ?? (a.runtime_id ? "未知" : "未绑定");
}

function providerSummary(rows) {
  const byP = new Map();
  for (const row of rows) {
    const { a, ws, rt } = row;
    if (a.archived) continue;
    const p = providerOf(row);
    const s = byP.get(p) ?? { provider: p, agents: 0, ws: new Set(), rts: new Map(), delivery_anomalies: 0, failed: 0, quota: 0, running: 0 };
    s.agents += 1;
    if (ws) s.ws.add(ws.id);
    if (rt) s.rts.set(rt.key, rt.status === "online");
    s.failed += a.recent?.failed ?? 0;
    s.delivery_anomalies += a.recent?.delivery_anomalies ?? 0;
    if (a.recent?.failed && QUOTA_KINDS.has(a.recent.last_error_kind)) s.quota += 1;
    s.running += a.tasks?.running ?? 0;
    byP.set(p, s);
  }
  return [...byP.values()].sort((x, y) => y.agents - x.agents);
}

function dimCell(v) {
  return v ? h("td", { class: "mono" }, v) : h("td", { class: "inherit", title: "未设置，继承 runtime 默认；实际值未知" }, "默认");
}

function configValueCell(value, field) {
  if (value == null || value === "") {
    return h("td", { "data-field": field, class: "inherit", title: "未设置，继承 runtime 默认；实际值未知" }, "默认");
  }
  const safe = safeConfigText(value, "已隐藏");
  if (safe === "已隐藏") return h("td", { "data-field": field, class: "muted" }, "已隐藏");
  return h("td", { "data-field": field, class: "mono" }, safe);
}

function agentIdentityCell(a, ws, showWs) {
  return h(
    "td",
    { class: "agent-name" },
    showWs ? wsTag(ws) : null,
    a.url ? extLink(a.url, null, a.name) : a.name,
  );
}

function configDataRow(a, ws, block, cells) {
  const degraded = isWsDegraded(ws);
  const selected = state.drawer?.kind === "agent" && state.drawer.agent?.id === a.id && state.drawer.agent?.workspace_id === a.workspace_id;
  const id = block === "runtime" ? `agent-row-${a.workspace_id}-${a.id}` : `agent-row-${a.workspace_id}-${a.id}-${block}`;
  return h(
    "tr",
    {
      id,
      class: `agent-row${degraded ? " is-stale" : ""}${a.archived ? " is-archived" : ""}${selected ? " is-selected" : ""}`,
      tabindex: "0",
      "aria-label": `打开 ${a.name}`,
      onclick: (event) => {
        if (event.target.closest("a, button, input")) return;
        openRecordDrawer("agent", a, event.currentTarget);
        if (state.drawer?.kind === "agent") state.drawer.rowId = id;
      },
      onkeydown: (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        openRecordDrawer("agent", a, event.currentTarget);
        if (state.drawer?.kind === "agent") state.drawer.rowId = id;
      },
    },
    ...cells,
  );
}

function agentRow({ a, ws, rt }, showWs, planMode) {
  const recent = a.recent ?? {};
  const degraded = isWsDegraded(ws);
  let rtCell;
  if (!a.runtime_id) rtCell = h("td", { class: "rt" }, h("span", { class: "tag warn" }, "未绑定"));
  else if (!rt) rtCell = h("td", { class: "rt muted" }, "未知 runtime");
  else
    rtCell = h(
      "td",
      { class: "rt", title: `${rt.device_info ?? ""}\n最后在线 ${absTime(rt.last_seen_at)}` },
      h("span", { class: `dot ${rt.status === "online" ? "ok" : "off"}` }),
      runtimeIcon(h, rt.provider),
      rt.name,
      rt.status !== "online" ? h("span", { class: "tag bad" }, `离线 ${ago(rt.last_seen_at)}`) : null,
    );

  const statusCell = h(
    "td",
    null,
    a.archived
      ? h("span", { class: "tag muted" }, "已归档")
      : h(
          "span",
          { class: `agent-status s-${a.status}` },
          a.status === "working" ? "工作中" : a.status === "idle" ? "空闲" : a.status,
        ),
    a.tasks?.running ? h("span", { class: "tag run" }, `运行 ${a.tasks.running}`) : null,
    a.tasks?.queued ? h("span", { class: "tag muted" }, `排队 ${a.tasks.queued}`) : null,
  );

  const failCell = recent.last_failed_at
    ? h(
        "td",
        { title: absTime(recent.last_failed_at) },
        errKindEl(recent.last_error_kind),
        " ",
        ago(recent.last_failed_at),
        recent.last_failed_issue_identifier ? h("span", { class: "mono muted" }, ` ${recent.last_failed_issue_identifier}`) : null,
      )
    : h("td", { class: "muted" }, "—");

  const picked = parseSel(state.route.sel).includes(a.id);
  const selected = state.drawer?.kind === "agent" && state.drawer.agent?.id === a.id && state.drawer.agent?.workspace_id === a.workspace_id;
  return h(
    "tr",
    {
      id: `agent-row-${a.workspace_id}-${a.id}`,
      class: `agent-row${degraded ? " is-stale" : ""}${a.archived ? " is-archived" : ""}${selected ? " is-selected" : ""}`,
      tabindex: "0",
      "aria-label": `打开 ${a.name}`,
      onclick: (event) => {
        if (event.target.closest("a, button, input")) return;
        openRecordDrawer("agent", a, event.currentTarget);
      },
      onkeydown: (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        openRecordDrawer("agent", a, event.currentTarget);
      },
    },
    planMode
      ? h(
          "td",
          null,
          h("input", {
            type: "checkbox",
            checked: picked && !a.archived,
            disabled: !!a.archived,
            title: a.archived ? "已归档" : "选择这个 agent",
            "aria-label": a.archived ? `${a.name} 已归档` : `选择 ${a.name}`,
            onchange: () => {
              const ids = parseSel(state.route.sel).filter((id) => id !== a.id);
              if (!picked) ids.push(a.id);
              setRoute({ sel: formatSel(ids) });
            },
          }),
        )
      : null,
    h(
      "td",
      { class: "agent-name" },
      showWs ? wsTag(ws) : null,
      a.url ? extLink(a.url, null, a.name) : a.name,
    ),
    ...(state.route.section === "configure" || planMode ? [
    rtCell,
    dimCell(a.model),
    dimCell(a.thinking_level),
    dimCell(a.service_tier),
    h("td", null, gitAgent(a) ? `仓库对照：${gitAgent(a).name || "已登记"}` : a.instructions ? "已有指令" : "无指令", a.instructions ? ` · ${[...a.instructions].length} 字` : ""),
    h("td", { class: "skill-bindings" }, skillRecords(a).length ? skillRecords(a).map(skill => h("div", { class: skill.enabled === false ? "muted" : "" }, skill.name || skill.id, skill.enabled === false ? "（停用）" : "")) : "无已知绑定"),
    h("td", null, a.mcp_bindings == null ? "绑定未知" : a.mcp_bindings.map(b => `${b.name || b.server_id}${b.enabled === false ? "（停用）" : ""}`).join("、") || "无库绑定", ({ managed: " · 有自有配置", hidden: " · 自有配置已隐藏", invalid: " · 自有配置无效", unknown: " · 自有配置未知" })[a.mcp_own_state || "unknown"] || ""),
    h("td", null, h("a", { href: "#/configure/runtime" }, `${COPY.runtime} →`)),
    ] : [statusCell,
    h("td", null, a.current_tasks == null ? h("span", { class: "muted" }, "未知") : a.current_tasks.length ? a.current_tasks.map(t => h("div", null, `${t.identifier || "未知任务"} · ${t.title || ""}`)) : h("span", { class: "muted" }, "无运行或排队任务")),
    h(
      "td",
      { class: "num" },
      h("span", { class: "ok-n", title: "已完成次数，包含单列的交付异常" }, `✓${recent.completed ?? 0}`),
      " ",
      h("span", { class: recent.failed ? "bad-n" : "muted" }, `✗${recent.failed ?? 0}`),
      recent.delivery_anomalies ? h("span", { class: "bad-n" }, `交付异常 ${recent.delivery_anomalies}`) : null,
    ),
    failCell,
    h("td", null, a.latest_run ? `${absTime(a.latest_run.created_at)} UTC+8 · ${RUN_STATUS_LABEL[a.latest_run.status] || a.latest_run.status} · ${a.latest_run.identifier || ""}` : "未知"),
    ]),
    h("td", null, h("a", { href: formatHash({ ...state.route, view: "agents", section: state.route.section === "configure" ? "" : "configure", q: "", sel: a.id, planMode: false }) }, state.route.section === "configure" ? "查看运行监控 →" : `查看 ${COPY.agent} →`)),
  );
}

function diffSnapshot() {
  const d = state.instructionDiff;
  if (d.status === "loading") return { level: "idle", text: "对账检查中…", title: "" };
  if (d.status === "error") return { level: "bad", text: `对账失败：${d.error?.code || "未知"}`, title: d.error?.message || "" };
  if (!d.data) return { level: "idle", text: "对账未检查", title: "点击页面中的「检查 / 刷新差异」读取" };
  const live = state.meta?.generated_at;
  const text = `对账于 ${hmOf(d.data.generated_at) || "—"} · 线上数据 ${live ? ago(live) : "未知"}`;
  const problems = Object.keys(d.data.source_errors || {}).length || (d.data.inaccessible_workspaces || []).length;
  return { level: problems ? "warn" : "ok", text, title: absTime(d.data.generated_at) };
}

function onAgentKind(id) {
  const drawerOpen = state.drawer?.kind === "agent" || state.drawer?.kind === "bot";
  if (drawerOpen) state.drawer = null;
  if (id === "plan") setRoute({ kind: "", planMode: true });
  else if (id === "bots" || id === "diff") setRoute({ kind: id, planMode: false });
  else setRoute({ kind: "", planMode: false, ...(state.route.planMode ? { sel: "" } : {}) });
  if (drawerOpen) renderDrawer();
}

function renderAgents() {
  const r = state.route;
  const planMode = r.planMode && !r.planPage && !r.kind;
  const title = r.section === "configure"
    ? pageHead(h, [{ label: COPY.agent }], COPY.agent)
    : [h("h2", null, "Agent 状态")];
  const kindBar = h("div", { class: "toolbar" },
    kindSwitch(h, { route: r, planMode, onKind: onAgentKind }),
    h("a", { href: formatHash({ ...r, section: r.section === "configure" ? "" : "configure" }), title: "保留当前筛选，切换运行监控与配置视图" }, r.section === "configure" ? "查看运行监控 →" : `查看 ${COPY.agent} →`));
  if (r.kind === "diff" && !r.planPage) {
    return [
      ...title,
      kindBar,
      ...renderInstructionDiff(h, {
        route: r,
        diff: state.instructionDiff,
        workspaces: state.meta?.workspaces ?? [],
        agents: state.agents,
        bots: state.bots?.items ?? [],
        sources: state.instructionSources,
        liveAt: state.meta?.generated_at,
        ago,
        absTime,
        matchesQuery,
        onCheck: checkInstructionDiff,
        setFilter: (filter) => {
          state.instructionDiff.filter = filter;
          render();
        },
        toggleRow: (key) => {
          const expanded = state.instructionDiff.expanded;
          if (expanded.has(key)) expanded.delete(key);
          else expanded.add(key);
          render();
        },
        openHref: (item) =>
          item.kind === "agent"
            ? formatHash({ ...r, kind: "", sel: item.id, q: "", planMode: false })
            : formatHash({ ...r, kind: "bots", sel: "", q: "", planMode: false }),
      }),
    ];
  }
  if (r.kind === "bots" && !r.planPage) {
    return [
      ...title,
      kindBar,
      ...renderBotPage(h, {
        route: r,
        payload: state.bots,
        nowMs: now(),
        ago,
        absTime,
        matchesQuery,
        setRoute,
        selectedId: state.drawer?.kind === "bot" ? state.drawer.bot?.id : "",
        openBot: (bot, opener) => openRecordDrawer("bot", bot, opener),
      }),
    ];
  }
  const all = agentRows();
  const scoped = all.filter(({ ws }) => !r.ws || ws?.slug === r.ws);
  const summary = providerSummary(scoped);

  const rows = scoped.filter((row) => {
    const { a, ws, rt } = row;
    if (r.sel && !r.planMode && !parseSel(r.sel).includes(a.id)) return false;
    if (!r.archived && a.archived) return false;
    if (r.provider && providerOf(row) !== r.provider) return false;
    if (r.failedOnly && !a.recent?.failed && !a.recent?.delivery_anomalies) return false;
    if (r.offlineOnly && a.runtime_id && rt?.status === "online") return false;
    if (r.hasInstructions && !(typeof a.instructions === "string" && a.instructions.trim())) return false;
    return matchesQuery(r.q, ...agentQueryFields(a, ws, rt));
  });

  const strip = h(
    "div",
    { class: "providers" },
    summary.map((s) => {
      const active = r.provider === s.provider;
      const online = [...s.rts.values()].filter(Boolean).length;
      const block = h(
        "button",
        {
          type: "button",
          class: `provider${active ? " active" : ""}`,
          "aria-pressed": active ? "true" : "false",
          onclick: () => setRoute({ provider: active ? "" : s.provider }),
        },
        h("span", { class: "p-name" }, runtimeIcon(h, s.provider), s.provider),
        h("span", { class: "p-main" }, `${s.agents} agent · ${s.ws.size} ws`),
        h(
          "span",
          { class: "p-sub" },
          h("span", { class: online < s.rts.size ? "bad-n" : "" }, `runtime ${online}/${s.rts.size} 在线`),
          " · ",
          h("span", { class: s.failed ? "bad-n" : "muted" }, `${state.recentWindowH}h 失败 ${s.failed} · 交付异常 ${s.delivery_anomalies}`),
          s.quota ? h("span", { class: "tag quota" }, `额度/限流 ${s.quota}`) : null,
        ),
      );
      if (!planMode) return block;
      return h(
        "div",
        { class: "provider-wrap" },
        block,
        h(
          "button",
          {
            type: "button",
            class: "text-btn",
            onclick: () => {
              const ids = rows.filter((row) => providerOf(row) === s.provider && !row.a.archived).map((row) => row.a.id);
              setRoute({ sel: formatSel([...parseSel(r.sel), ...ids]) });
            },
          },
          "全选本 provider",
        ),
      );
    }),
  );

  const toggle = (key, label) =>
    h(
      "label",
      { class: "check" },
      h("input", { type: "checkbox", checked: r[key], onchange: (e) => setRoute({ [key]: e.target.checked }) }),
      label,
    );

  const toolbar = h(
    "div",
    { class: "toolbar" },
    agentFocusControl(h, r, all.map(({a}) => a), () => setRoute({ sel: "" })),
    h(
      "div",
      { class: "seg", role: "group", "aria-label": "分组" },
      ["workspace", "provider"].map((g) =>
        h(
          "button",
          { type: "button", class: r.group === g ? "active" : "", "aria-pressed": r.group === g ? "true" : "false", onclick: () => setRoute({ group: g }) },
          g === "workspace" ? "按 workspace" : "按 provider",
        ),
      ),
    ),
    toggle("failedOnly", `只看 ${state.recentWindowH}h 有失败或交付异常`),
    toggle("offlineOnly", "只看离线 / 未绑定"),
    toggle("archived", "显示已归档"),
    toggle("hasInstructions", "只看有指令"),
    h("span", { class: "muted" }, `当前 ${currentScopeLabel(state.meta?.workspaces, r.ws)} ${rows.length} 个 agent · 全局 ${all.length} 个`),
  );

  const groups = new Map();
  for (const row of rows) {
    const key = r.group === "provider" ? providerOf(row) : row.ws?.name ?? row.a.workspace_id;
    if (!groups.has(key)) groups.set(key, { key, ws: r.group === "workspace" ? row.ws : null, rows: [] });
    groups.get(key).rows.push(row);
  }
  for (const g of groups.values())
    g.rows.sort((x, y) => (y.a.recent?.failed ?? 0) - (x.a.recent?.failed ?? 0) || x.a.name.localeCompare(y.a.name));

  const showWs = r.group === "provider";
  const inventory = Object.entries(state.ownerInventory || {})
    .filter(([, entry]) => !r.ws || entry.slug === r.ws);
  const inventoryNote = inventory.length ? h("p", { class: "muted" },
    "用户补采 · user-cli:desktop-api.multica.ai · ",
    inventory.map(([, entry]) => `${entry.slug}: ${entry.status === "ok" ? "成功" : "失败（使用常规缓存）"} · ${entry.collected_at || "未知时间"}`).join("； ")) : null;

  if (r.section === "configure" && !planMode) {
    const blockTable = (label, columns, block, cellsFor) => {
      if (!rows.length) return h("div", { class: "empty" }, "没有符合条件的 agent");
      const head = h("thead", null, h("tr", null, columns.map((c) => h("th", { scope: "col" }, c))));
      const bodies = [...groups.values()].map((g) =>
        h(
          "tbody",
          null,
          h(
            "tr",
            { class: "group-row" },
            h(
              "th",
              { colspan: columns.length, scope: "rowgroup" },
              g.ws ? wsTag(g.ws) : h("span", { class: "p-name" }, g.key),
              h("span", { class: "muted" }, ` ${g.rows.length}`),
            ),
          ),
          g.rows.map(({ a, ws, rt }) => configDataRow(a, ws, block, cellsFor(a, ws, rt))),
        ),
      );
      return h("div", { class: "table-wrap sticky-head", tabindex: 0, role: "region", "aria-label": label }, h("table", { class: "matrix" }, head, bodies));
    };
    const runtimeCells = (a, ws, rt) => {
      let rtCell;
      if (!a.runtime_id) rtCell = h("td", { class: "rt", "data-field": "runtime" }, h("span", { class: "tag warn" }, "未绑定"));
      else if (!rt) rtCell = h("td", { class: "rt muted", "data-field": "runtime" }, "未知 runtime");
      else {
        rtCell = h(
          "td",
          { class: "rt", "data-field": "runtime", title: `${rt.device_info ?? ""}\n最后在线 ${absTime(rt.last_seen_at)}` },
          h("span", { class: `dot ${rt.status === "online" ? "ok" : "off"}` }),
          runtimeIcon(h, rt.provider),
          rt.name,
          rt.status !== "online" ? h("span", { class: "tag bad" }, `离线 ${ago(rt.last_seen_at)}`) : null,
        );
      }
      const quota = quotaText(a);
      return [
        agentIdentityCell(a, ws, showWs),
        rtCell,
        configValueCell(a.model, "model"),
        configValueCell(a.thinking_level, "thinking"),
        configValueCell(a.service_tier, "tier"),
        h("td", { "data-field": "quota", class: quota === "未采集" ? "muted" : "mono", title: quota === "未采集" ? "接口没有逐 Agent 的额度字段" : null }, quota),
      ];
    };
    const dutyCells = (a, ws) => [
      agentIdentityCell(a, ws, showWs),
      h("td", { "data-field": "instructions" }, gitAgent(a) ? `仓库对照：${gitAgent(a).name || "已登记"}` : a.instructions ? "已有指令" : "无指令", a.instructions ? ` · ${[...a.instructions].length} 字` : ""),
      h("td", { class: "skill-bindings", "data-field": "skills" }, skillRecords(a).length ? skillRecords(a).map((skill) => h("div", { class: skill.enabled === false ? "muted" : "" }, skill.name || skill.id, skill.enabled === false ? "（停用）" : "")) : "无已知绑定"),
      h("td", { "data-field": "mcp" }, a.mcp_bindings == null ? "绑定未知" : a.mcp_bindings.map((b) => `${b.name || b.server_id}${b.enabled === false ? "（停用）" : ""}`).join("、") || "无库绑定", ({ managed: " · 有自有配置", hidden: " · 自有配置已隐藏", invalid: " · 自有配置无效", unknown: " · 自有配置未知" })[a.mcp_own_state || "unknown"] || ""),
      h("td", null, h("a", { href: formatHash({ ...state.route, view: "agents", section: "", q: "", sel: a.id, planMode: false }) }, "查看运行监控 →")),
    ];
    const boundaryCells = (a, ws) => [
      agentIdentityCell(a, ws, showWs),
      h("td", { "data-field": "boundary" }, boundaryText(a.instructions)),
    ];
    const fieldBlock = (id, label, note, columns, cellsFor) => h(
      "section",
      { class: "agent-block", "data-block": id, "data-readonly": "true", "data-writes": "0", "aria-label": label },
      h("h3", null, label),
      note ? h("p", { class: "muted" }, note) : null,
      blockTable(label, columns, id, cellsFor),
    );
    return [
      ...title,
      kindBar,
      sourceNotice((state.meta?.workspaces || []).filter(ws => !r.ws || ws.slug === r.ws), scoped.length),
      strip,
      inventoryNote,
      toolbar,
      fieldBlock("runtime", COPY.runtime, "只读。Runtime、模型、推理、Tier 与额度。", RUNTIME_COLUMNS, runtimeCells),
      fieldBlock("duty", "职责", null, DUTY_COLUMNS, dutyCells),
      fieldBlock("boundary", "边界", null, BOUNDARY_COLUMNS, boundaryCells),
    ];
  }

  const columns = agentColumns(r.section === "configure", planMode, state.recentWindowH);
  const head = h(
    "thead",
    null,
    h(
      "tr",
      null,
      columns.map((c) => h("th", { scope: "col" }, c)),
    ),
  );
  const bodies = [...groups.values()].map((g) =>
    h(
      "tbody",
      null,
      h(
        "tr",
        { class: "group-row" },
          h(
          "th",
          { colspan: columns.length, scope: "rowgroup" },
          g.ws ? wsTag(g.ws) : h("span", { class: "p-name" }, g.key),
          h("span", { class: "muted" }, ` ${g.rows.length}`),
        ),
      ),
      g.rows.map((row) => agentRow(row, showWs, planMode)),
    ),
  );

  const table = rows.length
    ? h("div", { class: "table-wrap sticky-head", tabindex: 0, role: "region", "aria-label": "Agent 状态" }, h("table", { class: "matrix" }, head, bodies))
    : h("div", { class: "empty" }, "没有符合条件的 agent");

  if (!planMode) return [...title, kindBar, sourceNotice((state.meta?.workspaces || []).filter(ws => !r.ws || ws.slug === r.ws), scoped.length), strip, inventoryNote, toolbar, table];
  const selected = selectedAgentRecords();
  const outside = outsideCount(parseSel(r.sel), rows.map((row) => row.a.id));
  const bar = h(
    "div",
    { class: "plan-bar" },
    h("span", null, selectionLabel(selected.length, workspaceAllowList(selected).length, outside)),
    h("button", { type: "button", onclick: () => setRoute({ sel: "" }) }, "清空"),
    h("button", { type: "button", onclick: exitPlanSelect }, "取消"),
    h(
      "button",
      {
        type: "button",
        disabled: selected.length === 0,
        onclick: () => setRoute({ planPage: "new", planMode: false, fromPlan: "" }),
      },
      "下一步",
    ),
  );
  return [...title, kindBar, sourceNotice((state.meta?.workspaces || []).filter(ws => !r.ws || ws.slug === r.ws), scoped.length), strip, toolbar, table, bar];
}

// ---------- render ----------

/** Full-page placeholder when there is nothing to show yet, or null. */
function emptyState() {
  const m = state.meta;
  if (!m) return state.fetchError ? `无法连接后端：${state.fetchError.message}` : "加载中…";
  if (m.workspaces?.length || m.generated_at) return null;
  if (m.collector?.error) return "还没有任何数据：采集没有成功过，原因见上方提示。";
  if (collectInterval() === 0) return "缓存为空：--refresh 0 只读缓存，不会采集。先运行一次 collect，或去掉 --refresh 0。";
  return "首轮采集进行中，完成后自动显示。";
}

function currentDecide() {
  return decideQueue({
    issues: state.issues,
    workspaces: state.meta?.workspaces ?? [],
    changes: state.changes?.items ?? [],
    nowMs: now(),
    historyIncomplete: state.changesNote != null,
  });
}

function decideNote() {
  if (state.changesNote === "loading") return "正在读取状态迁移。读完前，等待时长按最后活动估算，并标 ≥。";
  if (state.changesNote === "reset") return "状态迁移超出 7 天保留期，历史不完整。等待时长改按最后活动时间计算，并标 ≥。";
  if (state.changesNote === "incomplete") return "状态迁移日志太长，这次没有读完。等待时长改按最后活动时间计算，并标 ≥。";
  if (state.changesNote) return `状态迁移不可用（${state.changesNote}）。等待时长改按最后活动时间计算，并标 ≥。`;
  return null;
}

function renderDecide() {
  const model = currentDecide();
  const ready = layersReady();
  const visible = filterDecide(
    model.rows.map((row) => ({ ...row, assignee: assigneeName(row.issue.assignee) })),
    ready
      ? { type: state.route.type, query: state.route.q, layer: state.route.layer, match: state.route.match, gov: state.route.gov }
      : { type: state.route.type, query: state.route.q },
  );
  const { summary } = model;
  const longest = summary.longest;
  const note = decideNote();
  const degraded = isWsDegraded(model.acm);

  const stat = (n, label, level) =>
    h(
      "div",
      { class: `decide-stat${level ? ` ${level}` : ""}` },
      h("div", { class: "n" }, n),
      h("div", { class: "l" }, label),
    );

  const typeBtn = (type, label, count) =>
    h(
      "button",
      {
        type: "button",
        class: state.route.type === type ? "active" : "",
        "aria-pressed": state.route.type === type ? "true" : "false",
        onclick: () => setRoute({ type }),
      },
      `${label} ${count}`,
    );

  const pendingTitle = "层属性还没建或还没回填";
  const chipIds = [
    ["l5", "L5"],
    ["l4", "L4"],
    ["l3", "L3"],
    ["l2", "L2"],
    ["l1", "L1"],
    ["outside", "不在地图"],
    ["unassigned", "未归层"],
  ];
  const counts = ready ? layerCounts() : null;
  const chipCount = (id) => {
    if (!counts) return 0;
    if (id === "outside") return counts.outside.decide;
    if (id === "unassigned") return counts.unassigned.decide;
    return counts.layers.find((layer) => layer.id === id)?.decide ?? 0;
  };

  const head = h(
    "div",
    { class: "decide-head" },
    h(
      "div",
      null,
      h("h2", { class: "decide-title" }, "待批准"),
      h(
        "p",
        { class: "decide-sub" },
        model.acm
          ? `范围：${model.acm.name}。待验收、受阻和高优先巡检待决，等待最久的排在最前。${model.outside ? `其他 workspace 还有 ${model.outside} 条待验收 / 受阻，不在这一页。` : "其他 workspace 没有待验收或受阻。"}`
          : "范围：ACM Lab。快照里没有这个 workspace，所以这一页是空的。",
      ),
      h(
        "div",
        { class: "decide-stats", "data-decide-total": summary.total },
        stat(summary.total, "合计"),
        stat(summary.review, "待验收"),
        stat(summary.blocked, "受阻"),
        stat(summary.governance, "巡检待决"),
        stat(summary.over7, "等待超过 7 天", summary.over7 ? "warn" : ""),
        stat(
          longest ? formatWait(longest.ms, longest.approximate) : "—",
          "最久",
          longest?.level === "bad" || longest?.level === "warn" ? longest.level : "",
        ),
      ),
    ),
    h(
      "div",
      { class: `decide-layers${ready ? " is-live" : ""}`, title: ready ? "点击按该层筛选" : pendingTitle },
      h("div", { class: "decide-layers-label" }, "按主层"),
      ...chipIds.map(([id, name]) =>
        h(
          "button",
          {
            type: "button",
            class: `decide-layer${state.route.layer === id ? " active" : ""}`,
            disabled: !ready,
            title: ready ? "" : pendingTitle,
            onclick: () => ready && setRoute({ layer: state.route.layer === id ? "" : id }),
          },
          ready ? `${name} ${chipCount(id)}` : name,
        ),
      ),
    ),
  );

  const toolbar = h(
    "div",
    { class: "toolbar decide-toolbar" },
    h("div", { class: "seg", role: "group", "aria-label": "类型" }, typeBtn("", "全部", summary.total), typeBtn("review", "待验收", summary.review), typeBtn("blocked", "受阻", summary.blocked)),
    layerField(ready),
    matchField(ready),
    h(
      "label",
      { class: `check${ready ? "" : " is-pending"}`, title: ready ? "" : pendingTitle },
      h("input", { type: "checkbox", disabled: !ready, checked: state.route.gov, onchange: (e) => setRoute({ gov: e.target.checked }) }),
      "只看治理线",
    ),
    h(
      "div",
      { class: "seg", role: "group", "aria-label": "分组" },
      h("button", { type: "button", class: state.route.group === "layer" ? "" : "active", "aria-pressed": state.route.group === "layer" ? "false" : "true", onclick: () => setRoute({ group: "" }) }, "不分组"),
      h("button", { type: "button", disabled: !ready, class: state.route.group === "layer" ? "active" : "", title: ready ? "" : pendingTitle, onclick: () => ready && setRoute({ group: "layer" }) }, "按主层"),
    ),
    h("span", { class: "muted decide-hint" }, "点行打开运行记录，点标题打开来源"),
  );

  const table = h(
    "div",
    { class: "decide-wrap" },
    h(
      "table",
      { class: "decide-table" },
      h(
        "thead",
        null,
        h(
          "tr",
          null,
          ...["已等待", "Issue", "标题", "类型", "层", "负责人", "最近动静", "线"].map((name) => h("th", null, name)),
        ),
      ),
      h(
        "tbody",
        { "data-decide-rows": visible.length },
        visible.length
          ? decideRows(visible, degraded, ready)
          : h(
              "tr",
              null,
              h(
                "td",
                { colspan: "8", class: "empty" },
                model.acm
                  ? state.route.q || state.route.type || state.route.layer || state.route.gov
                    ? "没有符合筛选的 issue"
                    : "ACM Lab 现在没有待验收或受阻的 issue"
                  : "快照里没有 ACM Lab",
              ),
            ),
      ),
    ),
  );

  const foot = h(
    "div",
    { class: "decide-foot" },
    h("span", null, "已等待 = 进入当前状态至今；仅巡检待决按检测时间起算。超过 14 天标红，超过 7 天标黄。≥ 表示超出状态迁移保留期，改用最后活动时间。"),
    h("a", { href: "#/issues" }, "在全部事项中查看"),
  );

  const scanNote = state.governanceScan?.state === "ok"
    ? null
    : `只读巡检：${({ not_collected: "未采集", stale: "报告已过期", invalid: "报告不可读", incompatible: "报告范围不匹配", changed: "部分 issue 已变化，需重跑" })[state.governanceScan?.state] || "未采集"}；告警数量未知。`;
  const warnings = [scanNote, note, degraded ? "ACM Lab 这次快照是旧数据。" : null].filter(Boolean);
  return [
    head,
    state.governanceScan?.state === "ok" ? h("p", { class: "muted" }, `只读巡检：${state.governanceScan.detected_at}；巡检待决按 issue 去重，可能与待验收/受阻重叠。`) : null,
    warnings.length ? h("div", { class: "decide-note", role: "status" }, h("strong", null, "来源提示"), h("small", null, ` · ${warnings.join(" · ")}`)) : null,
    toolbar,
    table,
    foot,
  ].filter(Boolean);
}

function decideRows(rows, degraded, ready) {
  if (!ready || state.route.group !== "layer") return rows.map((row) => decideRow(row, degraded, ready));
  const order = ["l5", "l4", "l3", "l2", "l1", "outside", "unassigned"];
  const out = [];
  for (const id of order) {
    const group = rows.filter((row) => (issueLayer(row.issue)?.primary || "unassigned") === id);
    if (!group.length) continue;
    out.push(h("tr", { class: "decide-group" }, h("th", { colspan: "8" }, layerLabel(id))));
    out.push(...group.map((row) => decideRow(row, degraded, ready)));
  }
  return out;
}

function decideRow(row, degraded, ready) {
  const it = row.issue;
  const wait = row.wait;
  const motion = recentMotion(it);
  const typeClass = it.status === "blocked" ? "warn" : "info";
  const layer = issueLayer(it);
  return h(
    "tr",
    {
      class: `decide-row${degraded ? " is-stale" : ""}`,
      tabindex: "0",
      "data-level": wait.level,
      "data-approx": wait.approximate ? "1" : "0",
      onclick: (e) => {
        if (e.target.closest("a, details")) return;
        openDrawer(it, e.currentTarget);
      },
    },
    h(
      "td",
      { class: "decide-wait" },
      h("span", { class: `wait-main ${wait.level}` }, formatWait(wait.ms, wait.approximate)),
      h("span", { class: "wait-since" }, formatSince(wait.iso, now())),
    ),
    h("td", { class: "ident" }, it.identifier || it.id),
    h("td", null, extLink(it.url, { class: "decide-title", title: it.url ? "打开来源" : "无法生成链接" }, it.title || ""),
      ...(it.governance_findings || []).map(f => h("details", null,
        h("summary", null, `${f.rule} · 巡检待决`),
        h("p", null, `${f.code} · 置信度 ${f.confidence} · ${f.detected_at}`),
        h("pre", { class: "governance-evidence" }, JSON.stringify({ 当前值: f.current, 候选值: f.candidate, 证据: f.evidence, 白名单: f.whitelist }, null, 2))))),
    h("td", null, h("span", { class: `tag ${typeClass}` }, STATUS_LABEL[it.status] ?? it.status)),
    ready
      ? h("td", null, layerBar(h, layer), " ", layerLabel(layer?.primary))
      : h("td", { class: "decide-pending", title: "层属性还没建" }, h("span", { class: "layer-bar is-placeholder", "aria-hidden": "true" }), "未建"),
    h("td", null, row.assignee),
    h(
      "td",
      { class: "decide-motion", title: motion.at ? absTime(motion.at) : "" },
      h("span", null, motion.label),
      h("span", { class: "muted" }, motion.at ? ` · ${ago(motion.at)}` : ""),
    ),
    ready
      ? h("td", null, layer?.governance ? h("span", { class: "tag warn" }, "治理") : "—")
      : h("td", { class: "decide-pending", title: "层属性还没建" }, "—"),
  );
}

function skillAlert() {
  const counts = state.skills?.attention?.counts || {};
  return (counts.missing || 0) + (counts.modified || 0) + (counts.version_changed || 0) > 0;
}

function openMcp(id, opener) {
  const rowId = `mcp-row-${id}`;
  state.drawer = { kind: "mcp", id, rowId, opener: opener || document.activeElement };
  render();
  renderDrawer();
  // 不能在 Enter keydown 里同步聚焦关闭按钮：同一个 Enter 的 keypress
  // 会激活刚聚焦的按钮，把抽屉立刻关掉。等这个按键序列结束再聚焦。
  setTimeout(() => document.querySelector("#drawer .drawer-close")?.focus(), 0);
}

function focusMcp(idOrRef, openerOrOrigin) {
  const items = state.mcp?.items || [];
  const byId = items.find((row) => row.id === idOrRef);
  const item = byId || resolveMcp(items, idOrRef);
  // A URL or skill link names one workspace/server entry. Keep that entry;
  // only an item id (which changes on restart) falls back to the first ref.
  const ref = item && mcpMatches(item, idOrRef) ? idOrRef : (item ? (mcpRef(item) || idOrRef) : idOrRef);
  if (!ref) return;
  if (item) state.expandedMcp.add(item.source_class || "multica_only");
  const origin = typeof openerOrOrigin === "string"
    ? openerOrOrigin
    : (state.route.view === "skills" && state.route.focus ? skillOrigin(state.route.focus) : "");
  const patch = { view: "mcp", section: "configure", focus: ref };
  if (origin) patch.origin = origin;
  else if (state.route.focus !== ref) patch.origin = "";
  if (state.route.view !== "mcp") Object.assign(patch, { source: "", mcpStatus: "", tool: "", mcpAssigned: false, mcpTidy: false, q: "" });
  setRoute(patch);
}

function mcpCtx() {
  return {
    h,
    route: state.route,
    mcp: state.mcp,
    setRoute,
    ago,
    absTime,
    copyWithFallback: (text) => copyWithFallback(text),
    openMcp,
    focusMcp,
    focusSkill,
    retreatFocus,
    originText: describeOrigin(state.route.origin, state.agents),
    focusState: pageFocusState(),
    focusActions: { onBack: retreatFocus, onRetry: () => { void retryFocus(); } },
    toggleMcpGroup,
    expandedMcp: state.expandedMcp,
    drawerMcp: state.drawer?.kind === "mcp" ? state.drawer.id : "",
    closeDrawer,
  };
}

function toggleMcpGroup(id) {
  if (state.expandedMcp.has(id)) state.expandedMcp.delete(id);
  else state.expandedMcp.add(id);
  render();
}

function toolSignal(signal) {
  if (signal === "issues") {
    const summary = currentDecide().summary;
    return `待验收 ${summary.review} · 受阻 ${summary.blocked}`;
  }
  if (signal === "workspaces") {
    const list = state.meta?.workspaces ?? [];
    const bad = list.find((ws) => ws.collect_state === "error" || ws.collect_state === "stale");
    const detail = bad ? ` · ${bad.name} ${bad.collect_state === "error" ? errKind(bad.error?.kind) || "失败" : "过期"}` : "";
    return `${list.length} 个${detail}`;
  }
  if (signal === "skills") {
    const payload = state.skills;
    if (!payload || payload.ok === false) return "清单还没接上";
    const count = payload.items?.length ?? 0;
    const badge = badgeOf(payload);
    const debt = payload.attention?.baseline_debt ?? 0;
    return `${count} 条 · 待处理 ${badge} · 基线债 ${debt}`;
  }
  if (signal === "agents") return `${state.agents.filter((agent) => !agent.archived).length} 个 agent`;
  if (signal === "instructions") {
    const n = state.agents.filter((agent) => !agent.archived && typeof agent.instructions === "string" && agent.instructions.trim()).length;
    return n ? `${n} 条有指令` : "还没有指令";
  }
  if (signal === "bots") {
    const payload = state.bots;
    if (!payload) return "花名册加载中";
    if (payload.ok === false) return payload.reason === "absent" ? "本机未登录" : "花名册还没接上";
    return `${payload.items?.length ?? 0} 个`;
  }
  if (signal === "daemon") {
    const online = state.runtimes.filter((rt) => rt.status === "online").length;
    return online ? `${online} 个在线` : "没有在线 runtime";
  }
  if (signal === "quota") {
    const n = state.agents.filter((agent) => QUOTA_KINDS.has(agent.recent?.last_error_kind)).length;
    return n ? `${n} 个最近额度或限流失败` : "最近没有额度失败";
  }
  if (signal === "mcp") {
    const payload = state.mcp;
    if (!payload || payload.absent) return "还没接上";
    if (payload.ok === false) return "MCP 数据无效";
    const n = payload.items?.length ?? 0;
    const att = payload.attention || {};
    const counts = att.counts || {};
    const broken = (counts.broken || 0) + (counts.ignored || 0) + (counts.shadowed || 0) + (counts.may_fail || 0);
    const pending = counts.drift || 0;
    const u = payload.unknown || {};
    const unread = (u.local_files || []).length + (u.project_files || []).length + (u.library || []).length + (u.bindings || []).length + (u.own_hidden || 0) + (u.own_invalid || 0) + (u.key && u.key !== "ok" ? 1 : 0) + (u.multica && u.multica !== "collected" ? 1 : 0);
    if (unread) {
      const bits = [`${n} 个 server`, `坏了 ${broken}`, `待处理 ${pending}`];
      return `${bits.join(" · ")} · ${unread} 个来源没读到`;
    }
    if (broken || pending) return `${n} 个 server · 坏了 ${broken} · 待处理 ${pending}`;
    return `${n} 个 server · 无待处理`;
  }
  if (signal === "usage") return usageSignal(state.usage);
  return "";
}

function atlasCtx() {
  return {
    h,
    extLink,
    setRoute,
    follow,
    openDrawer,
    route: state.route,
    issues: state.issues,
    meta: state.meta,
    agents: state.agents,
    runtimes: state.runtimes,
    acm: acmWorkspace(),
    nowMs: now(),
    changes: state.changes?.items ?? [],
    historyIncomplete: state.changesNote != null,
    report: MOCK ? null : state.layerReport,
    countsFromApi: !MOCK,
    assigneeName,
    ago,
    absTime,
    matchesQuery,
    statusLabel: (status) => STATUS_LABEL[status] ?? status,
    toolSignal,
    skillsAlert: skillAlert(),
    mcpAlert: mcpBadgeOf(state.mcp) > 0,
    mcpAbsent: !state.mcp || !!state.mcp.absent,
    usageAlert: usageAlert(state.usage),
    usage: state.usage,
    runMetrics: state.runMetrics,
    skills: state.skills,
    evidence: state.evidence,
    reviewDays: state.reviewDays,
    expandedSkills: state.expandedSkills,
    drawerSkill: state.drawer?.kind === "skill" ? skillKey(state.drawer.skill) : "",
    openSkill,
    focusSkill,
    retreatFocus,
    openLinkedMcp: (ref) => focusMcp(ref, state.route.focus ? skillOrigin(state.route.focus) : ""),
    originText: describeOrigin(state.route.origin, state.agents),
    linkedMcp: mcpForSkill(state.route.view === "skills" ? state.route.focus : "", state.agents, state.mcp?.items),
    focusState: pageFocusState(),
    focusActions: { onBack: retreatFocus, onRetry: () => { void retryFocus(); } },
    skillContent: state.skillContent,
    loadSkillContent,
    toggleSkillGroup,
    setReviewDays,
    closeDrawer,
  };
}

function renderMain() {
  const main = document.getElementById("main");
  const view = state.route.view;
  if (view === "configure" && state.route.section === "runtime") {
    if (!runtimeConfig) runtimeConfig = createRuntimeConfig(h, () => ({
      agents: state.agents, runtimes: state.runtimes, workspaces: state.meta?.workspaces || [],
    }), fetch, MOCK ? "静态 mock 没有执行接口，请使用隔离的运行时 fixture 服务。" : "");
    if (main.firstChild !== runtimeConfig.element || main.childNodes.length !== 1) main.replaceChildren(runtimeConfig.element);
    renderedView = view;
    return;
  }
  if (runtimeConfig) { runtimeConfig.dispose(); runtimeConfig = null; }
  const sameView = renderedView === view;
  const listScroll = sameView ? captureScroll(main, SKILLS_LIST_SCROLL) : [];
  const windowScroll = sameView ? { top: window.scrollY || 0, left: window.scrollX || 0 } : null;
  renderedView = view;
  const deepFocus = (view === "skills" || view === "mcp") && state.route.focus && !state.route.evidence;
  const empty = ["configure", "schedules", "health", "settings"].includes(view) ? null : emptyState();
  if (empty && !deepFocus) {
    main.replaceChildren(h("div", { class: "empty big" }, empty));
    restoreViewScroll(main, listScroll, windowScroll);
    return;
  }
  const ctx = atlasCtx();
  const parts =
    ["configure", "runs", "schedules", "health", "settings"].includes(view) ? renderContainer() :
    view === "agents" && state.route.planPage
      ? renderPlanPage()
      : view === "agents"
      ? renderAgents()
      : view === "decide"
        ? renderDecide()
        : view === "skills"
          ? (state.route.evidence ? renderEvidence(ctx) : renderSkills(ctx))
            : view === "mcp"
            ? renderMcp(mcpCtx())
            : view === "hooks"
            ? renderHooks({ h, route: state.route, hooks: state.hooks, setRoute })
            : view === "usage"
            ? renderUsage(ctx)
            : view === "metrics"
            ? renderRunMetrics(ctx)
            : view === "map" && state.route.layer
            ? renderLayer(ctx)
            : view === "map"
              ? renderMap(ctx)
              : renderIssues();
  placeChildren(main, parts);
  restoreViewScroll(main, listScroll, windowScroll);
}

function restoreViewScroll(main, listScroll, windowScroll) {
  const gen = ++scrollRestoreGen;
  const apply = () => {
    restoreScroll(main, listScroll, SKILLS_LIST_SCROLL);
    if (windowScroll && (windowScroll.top || windowScroll.left)) window.scrollTo(windowScroll.left, windowScroll.top);
  };
  apply();
  requestAnimationFrame(() => {
    if (gen !== scrollRestoreGen) return;
    apply();
  });
}

function render() {
  const search = document.getElementById("search");
  if (document.activeElement !== search && search.value !== state.route.q) search.value = state.route.q;
  const view = state.route.view;
  search.placeholder =
    state.route.view === "hooks" ? "搜索 hook 事件 / 来源" :
    state.route.view === "mcp" ? "搜索 server / 工具 / workspace / agent" :
    view === "decide" ? "搜索待批准的 issue" : view === "agents" ? "搜索说明 / 指令 / skill / workspace" : view === "map" && state.route.layer ? "搜索本层 issue" : view === "skills" && state.route.evidence ? "搜索证据名称 / 来源" : view === "skills" ? "搜索 skill" : view === "mcp" ? "搜索 agent / server / workspace" : view === "usage" ? "搜索 runtime / provider" : view === "metrics" ? "搜索 run / issue / 规则 / evidence" : "搜索 identifier / 标题 / agent / 模型";
  renderChrome();
  renderMain();
  applyDeepFocus();
  if (!MOCK && (view === "decide" || view === "map")) void ensureChanges();
  if (state.route.evidence) void ensureEvidence();
  ensurePlans();
  syncChromeOffsets();
}

// ---------- boot ----------

const search = document.getElementById("search");
let searchTimer;
search.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => setRoute({ q: search.value.trim() }), 120);
});

document.addEventListener("keydown", (e) => {
  const typing = e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement;
  if (e.key === "Escape") {
    if (state.drawer) {
      closeDrawer();
      return;
    }
    if (e.target === search) {
      search.value = "";
      setRoute({ q: "" });
      search.blur();
      return;
    }
    if (state.route.view === "agents" && state.route.planMode && !state.route.planPage) exitPlanSelect();
    return;
  }
  if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === "/") {
    e.preventDefault();
    search.focus();
    search.select();
  } else if (viewForKey(e.key)) {
    const next = viewForKey(e.key);
    if (next === "agents") {
      const resetPlan = state.route.planPage || state.route.planMode;
      setRoute({ view: "agents", section: "", kind: "", ...(resetPlan ? { planPage: "", planMode: false, planId: "", fromPlan: "", sel: "" } : {}) });
    } else setRoute({ view: next });
  }
  else if ((e.key === "[" || e.key === "]") && state.route.view === "map" && /^l[1-5]$/.test(state.route.layer)) {
    const layer = stepLayer(state.route.layer, e.key === "]" ? "next" : "prev");
    if (layer) setRoute({ layer });
  }
});

document.querySelectorAll(".tab").forEach((t) =>
  t.addEventListener("click", (e) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button) return;
    e.preventDefault();
    location.hash = t.getAttribute("href");
  }),
);

syncFromLocation();
refresh(true);
if (!MOCK) setInterval(refresh, META_POLL_MS);
setInterval(() => {
  renderChrome();
  syncChromeOffsets();
}, 5_000);
function syncPlanClock() {
  if (state.route.view !== "agents" || state.route.planPage !== "review") return;
  const plan = detailPlan(state.route.planId);
  const node = document.querySelector("[data-plan-clock]");
  if (!plan || !node) return;
  const line = clockLine(plan, Date.now());
  const expired = line.expired ? "1" : "0";
  if (node.dataset.planExpired !== expired) {
    const activeId = document.activeElement?.id || "";
    render();
    if (activeId) document.getElementById(activeId)?.focus();
    return;
  }
  node.dataset.planClock = line.clock;
  if (node.textContent !== line.text) node.textContent = line.text;
}

setInterval(syncPlanClock, 1000);
setInterval(() => {
  if (MOCK || state.route.view !== "agents" || state.route.planPage !== "list") return;
  void planReads.refreshList();
}, 15_000);
