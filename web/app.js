/* ==========================================================================
   AdLoom · zero-dependency local cockpit
   All quantitative results come from the local Python API.  This file only
   handles interaction, formatting, charts and exports.
   ========================================================================== */

(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  const PALETTE = ["#FFB454", "#FF7E99", "#6EDCFF", "#B7A0FF", "#9FE7A8", "#F4E07A", "#FF9D6C", "#7BE0D2"];
  const TAB_PANELS = { allocate: "panel-allocate", unit: "panel-unit", experiment: "panel-experiment" };
  const DRAFT_KEY = "adloom.draft.v1";
  const MAX_CHANNELS = 30;

  class ApiError extends Error {
    constructor(message, status = 0, fields = {}) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.fields = fields;
    }
  }

  const state = {
    demo: null,
    isDemo: true,
    initialized: false,
    tab: "allocate",
    channels: [],
    totalBudget: 300000,
    scenarioName: "自定义投放方案",
    selectedCurve: null,
    plan: null,
    planError: null,
    seq: { plan: 0, unit: 0, expPlan: 0, expAnalysis: 0 },
    pending: { plan: false, unit: false, expPlan: false, expAnalysis: false },
    unitInputs: null,
    unitSource: null,
    unitResult: null,
    expPlanInput: null,
    expPlanResult: null,
    expAnalysisInput: null,
    expAnalysisResult: null,
    expExamples: null,
  };

  const timers = { plan: null, unit: null, expPlan: null, expAnalysis: null, save: null };

  /* ------------------------------------------------------------------------
     Small utilities
     ------------------------------------------------------------------------ */

  const deepClone = (value) => JSON.parse(JSON.stringify(value));
  const isFiniteNumber = (value) => typeof value === "number" && Number.isFinite(value);
  const toNumOrNull = (value) => {
    if (value === "" || value === null || value === undefined) return null;
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  };
  const safeColor = (value, fallback = "#6EDCFF") =>
    typeof value === "string" && /^#[0-9a-fA-F]{6}$/.test(value) ? value : fallback;

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[char]));
  }
  const esc = escapeHtml;

  function setText(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  }

  function setValue(id, value) {
    const el = document.getElementById(id);
    if (el) el.value = value;
  }

  const numberFormatters = new Map();
  function fmtNum(value, digits = 0) {
    if (value === null || value === undefined || value === "") return "—";
    const n = Number(value);
    if (!Number.isFinite(n)) return "—";
    const key = `${digits}:${digits}`;
    if (!numberFormatters.has(key)) {
      numberFormatters.set(key, new Intl.NumberFormat("zh-CN", {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      }));
    }
    const cleaned = Object.is(n, -0) ? 0 : n;
    return numberFormatters.get(key).format(cleaned).replace(/-/g, "−");
  }

  const fmtInt = (value) => fmtNum(value, 0);

  function fmtCny(value, digits = 0) {
    if (value === null || value === undefined || value === "") return "—";
    let n = Number(value);
    if (!Number.isFinite(n)) return "—";
    const threshold = 0.5 * Math.pow(10, -digits);
    if (Math.abs(n) < threshold) n = 0;
    return `${n < 0 ? "−" : ""}¥${fmtNum(Math.abs(n), digits)}`;
  }

  function fmtCnySigned(value, digits = 0) {
    if (value === null || value === undefined || value === "") return "—";
    let n = Number(value);
    if (!Number.isFinite(n)) return "—";
    const threshold = 0.5 * Math.pow(10, -digits);
    if (Math.abs(n) < threshold) n = 0;
    if (n > 0) return `+¥${fmtNum(n, digits)}`;
    if (n < 0) return `−¥${fmtNum(Math.abs(n), digits)}`;
    return `¥${fmtNum(0, digits)}`;
  }

  function fmtPct(value, digits = 1, signed = false) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    let v = Number(value) * 100;
    const threshold = 0.5 * Math.pow(10, -digits);
    if (Math.abs(v) < threshold) v = 0;
    if (signed && v > 0) return `+${fmtNum(v, digits)}%`;
    return `${fmtNum(v, digits)}%`;
  }

  function fmtSignedNum(value, digits = 1, suffix = "") {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    let n = Number(value);
    const threshold = 0.5 * Math.pow(10, -digits);
    if (Math.abs(n) < threshold) n = 0;
    if (n > 0) return `+${fmtNum(n, digits)}${suffix}`;
    if (n < 0) return `−${fmtNum(Math.abs(n), digits)}${suffix}`;
    return `${fmtNum(0, digits)}${suffix}`;
  }

  function fmtX(value, digits = 2) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    return `${fmtNum(value, digits)}×`;
  }

  function fmtPValue(value) {
    if (!Number.isFinite(Number(value))) return "—";
    if (Number(value) < 0.0001) return "<0.0001";
    return Number(value).toFixed(4);
  }

  function fmtInputNum(value) {
    if (value === null || value === undefined || value === "") return "";
    const n = Number(value);
    if (!Number.isFinite(n)) return "";
    return String(Number(n.toFixed(6)));
  }

  function fmtAxisCny(value) {
    const n = Number(value);
    if (!Number.isFinite(n) || n === 0) return "¥0";
    const sign = n < 0 ? "−¥" : "¥";
    const a = Math.abs(n);
    if (a >= 100000000) return `${sign}${fmtNum(a / 100000000, a >= 1000000000 ? 0 : 1)}亿`;
    if (a >= 10000) {
      const w = a / 10000;
      return `${sign}${fmtNum(w, w >= 10 ? 0 : 1)}万`;
    }
    if (a >= 1000) return `${sign}${fmtNum(a / 1000, a >= 10000 ? 0 : 1)}k`;
    return `${sign}${fmtNum(a, 0)}`;
  }

  function fmtAxisCount(value) {
    const n = Number(value);
    if (!Number.isFinite(n) || n === 0) return "0";
    const sign = n < 0 ? "−" : "";
    const a = Math.abs(n);
    if (a >= 100000000) return `${sign}${fmtNum(a / 100000000, 1)}亿`;
    if (a >= 10000) {
      const w = a / 10000;
      return `${sign}${fmtNum(w, w >= 10 ? 0 : 1)}万`;
    }
    if (a >= 1000) return `${sign}${fmtNum(a / 1000, a >= 10000 ? 0 : 1)}k`;
    return `${sign}${fmtNum(a, 0)}`;
  }

  function shortChannelName(name) {
    const stripped = String(name ?? "").replace(/(信息流|广告|种草|营销|推广|投放)$/g, "").trim();
    return (stripped || String(name ?? "")).slice(0, 4);
  }

  function round2(value) {
    return Number(Number(value).toFixed(2));
  }

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  /* deterministic, easy-to-read axis rounding (Heckbert-style) */
  function niceNum(range, round) {
    if (!Number.isFinite(range) || range <= 0) return 1;
    const exponent = Math.floor(Math.log10(range));
    const fraction = range / Math.pow(10, exponent);
    let niceFraction;
    if (round) {
      if (fraction < 1.5) niceFraction = 1;
      else if (fraction < 3) niceFraction = 2;
      else if (fraction < 7) niceFraction = 5;
      else niceFraction = 10;
    } else if (fraction <= 1) niceFraction = 1;
    else if (fraction <= 2) niceFraction = 2;
    else if (fraction <= 5) niceFraction = 5;
    else niceFraction = 10;
    return niceFraction * Math.pow(10, exponent);
  }

  function niceDomain(min, max, tickCount = 4) {
    if (!Number.isFinite(min) || !Number.isFinite(max)) {
      return { min: 0, max: 1, ticks: [0, 0.25, 0.5, 0.75, 1] };
    }
    if (min === max) {
      if (min === 0) { min = -1; max = 1; }
      else { const pad = Math.abs(min) * 0.15 || 1; min -= pad; max += pad; }
    }
    const range = niceNum(max - min, false);
    const step = niceNum(range / Math.max(1, tickCount - 1), true);
    const niceMin = Math.floor(min / step) * step;
    const niceMax = Math.ceil(max / step) * step;
    const ticks = [];
    const count = Math.round((niceMax - niceMin) / step);
    for (let i = 0; i <= count; i += 1) ticks.push(niceMin + i * step);
    return { min: niceMin, max: niceMax, step, ticks };
  }

  /* ------------------------------------------------------------------------
     API, pending indicator, toasts, drafts
     ------------------------------------------------------------------------ */

  async function apiJson(url, options = {}) {
    let response;
    try {
      response = await fetch(url, options);
    } catch (error) {
      throw new ApiError("无法连接本地服务。请确认运行 AdLoom 的终端窗口仍然打开，然后重试。", 0);
    }
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      throw new ApiError(`本地服务返回了无法解析的响应（HTTP ${response.status}）。`, response.status);
    }
    if (!response.ok) {
      const error = data && data.error ? data.error : {};
      throw new ApiError(error.message || `请求失败（HTTP ${response.status}）`, response.status, error.fields || {});
    }
    return data;
  }

  function postJson(url, payload) {
    return apiJson(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  }

  function setPending(key, value) {
    state.pending[key] = Boolean(value);
    const any = Object.values(state.pending).some(Boolean);
    const indicator = $("#calc-indicator");
    if (indicator) indicator.hidden = !any;
  }

  function toast(message, type = "info") {
    const container = $("#toast-container");
    if (!container) return;
    const node = document.createElement("div");
    node.className = `toast${type === "error" ? " is-error" : ""}`;
    node.textContent = message;
    container.appendChild(node);
    window.setTimeout(() => {
      node.classList.add("is-leaving");
      window.setTimeout(() => node.remove(), 300);
    }, 3600);
  }

  function markDirty() {
    const wasDemo = state.isDemo;
    state.isDemo = false;
    state.scenarioName = "自定义投放方案";
    if (wasDemo) updateChromeLabels();
    scheduleSaveDraft();
  }

  function scheduleSaveDraft() {
    window.clearTimeout(timers.save);
    timers.save = window.setTimeout(saveDraftNow, 220);
  }

  function saveDraftNow() {
    if (state.isDemo || !state.initialized) return;
    try {
      const draft = {
        version: 1,
        savedAt: Date.now(),
        scenarioName: state.scenarioName,
        channels: state.channels,
        totalBudget: Number.isFinite(state.totalBudget) ? state.totalBudget : null,
        selectedCurve: state.selectedCurve,
        unitInputs: state.unitInputs,
        unitSource: state.unitSource,
        expPlanInput: state.expPlanInput,
        expAnalysisInput: state.expAnalysisInput,
      };
      localStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
    } catch (error) {
      /* storage can be unavailable in hardened browser profiles; the app still works */
    }
  }

  function readDraft() {
    try {
      const raw = localStorage.getItem(DRAFT_KEY);
      if (!raw) return null;
      const draft = JSON.parse(raw);
      if (!draft || draft.version !== 1 || !Array.isArray(draft.channels) || draft.channels.length === 0) return null;
      if (!draft.expPlanInput || !draft.expAnalysisInput || !draft.unitInputs) return null;
      return draft;
    } catch (error) {
      return null;
    }
  }

  function removeDraft() {
    try { localStorage.removeItem(DRAFT_KEY); } catch (error) { /* ignore */ }
  }

  function firstActiveChannelId() {
    const found = state.channels.find((channel) => channel.active);
    return found ? found.id : (state.channels[0] ? state.channels[0].id : null);
  }

  function buildAnalysisInputFromDemo(demo, exampleKey = null) {
    const examples = (demo.experiment && demo.experiment.examples) || {};
    const source = exampleKey && examples[exampleKey]
      ? examples[exampleKey]
      : demo.experiment.analysis;
    return {
      control: { visitors: source.control.visitors, conversions: source.control.conversions },
      variant: { visitors: source.variant.visitors, conversions: source.variant.conversions },
      label: source.label || (exampleKey ? "示例读数" : "示例读数 · 虚构数据"),
    };
  }

  function loadDemoIntoState(demo, exampleKey = null) {
    state.isDemo = true;
    state.scenarioName = demo.scenario_name;
    state.totalBudget = demo.scenario.total_budget;
    state.channels = deepClone(demo.scenario.channels);
    state.selectedCurve = firstActiveChannelId();
    state.unitInputs = deepClone(demo.unit.inputs);
    state.unitSource = demo.unit.source_channel || null;
    state.expPlanInput = deepClone(demo.experiment.plan);
    state.expAnalysisInput = buildAnalysisInputFromDemo(demo, exampleKey);
    state.expExamples = deepClone(demo.experiment.examples || {});
  }

  function hydrateDraft(draft, demo) {
    if (!draft || !Array.isArray(draft.channels) || draft.channels.length === 0) return false;
    state.isDemo = false;
    state.scenarioName = typeof draft.scenarioName === "string" && draft.scenarioName.trim()
      ? draft.scenarioName.slice(0, 100)
      : "自定义投放方案";
    state.channels = deepClone(draft.channels);
    for (let i = 0; i < state.channels.length; i += 1) {
      const channel = state.channels[i];
      if (!channel || typeof channel !== "object") return false;
      if (!channel.id) channel.id = `custom-${i + 1}`;
      channel.color = safeColor(channel.color, PALETTE[i % PALETTE.length]);
      channel.active = channel.active !== false;
      channel.cost_model = channel.cost_model === "cpm" ? "cpm" : "cpc";
      channel.name = typeof channel.name === "string" && channel.name ? channel.name : `渠道 ${i + 1}`;
    }
    state.totalBudget = Number.isFinite(Number(draft.totalBudget)) && draft.totalBudget !== null
      ? Number(draft.totalBudget)
      : 0;
    state.selectedCurve = typeof draft.selectedCurve === "string" && state.channels.some((c) => c.id === draft.selectedCurve)
      ? draft.selectedCurve
      : firstActiveChannelId();
    state.expExamples = deepClone((demo.experiment && demo.experiment.examples) || {});
    state.unitInputs = { ...deepClone(demo.unit.inputs), ...deepClone(draft.unitInputs || {}) };
    state.unitSource = typeof draft.unitSource === "string" ? draft.unitSource : null;
    state.expPlanInput = { ...deepClone(demo.experiment.plan), ...deepClone(draft.expPlanInput || {}) };
    const fallbackAnalysis = buildAnalysisInputFromDemo(demo, null);
    const incomingAnalysis = draft.expAnalysisInput || {};
    if (incomingAnalysis.control && incomingAnalysis.variant) {
      state.expAnalysisInput = {
        control: { ...incomingAnalysis.control },
        variant: { ...incomingAnalysis.variant },
        label: typeof incomingAnalysis.label === "string" ? incomingAnalysis.label : "本机草稿读数",
      };
    } else {
      state.expAnalysisInput = fallbackAnalysis;
    }
    return true;
  }

  /* ------------------------------------------------------------------------
     Chrome, tabs, boot
     ------------------------------------------------------------------------ */

  function updateChromeLabels() {
    const chip = $("#context-chip");
    const stamp = $("#demo-stamp");
    if (chip) chip.classList.toggle("is-demo", state.isDemo);
    if (stamp) stamp.classList.toggle("is-demo", state.isDemo);
    setText("context-text", state.isDemo ? "虚构演示 · 澄野生活" : "自定义方案 · 本地草稿");
    setText("demo-stamp-text", state.isDemo ? "虚构演示数据 · 澄野生活" : "自定义推演 · 仅保存在本机");
    if (chip) chip.title = state.isDemo
      ? "当前为虚构演示方案，所有数字仅用于展示产品能力。"
      : "当前为自定义方案；修改会自动保存在这个浏览器本地。";
  }

  function switchTab(tab, options = {}) {
    if (!TAB_PANELS[tab]) return;
    state.tab = tab;
    $$(".tab").forEach((button) => {
      const on = button.dataset.tab === tab;
      button.classList.toggle("is-active", on);
      button.setAttribute("aria-selected", on ? "true" : "false");
      button.tabIndex = on ? 0 : -1;
    });
    $$(".panel").forEach((panel) => {
      const on = panel.id === TAB_PANELS[tab];
      panel.classList.toggle("is-active", on);
      panel.hidden = !on;
    });
    if (!options.initial) {
      const url = new URL(window.location.href);
      url.searchParams.set("tab", tab);
      if (tab !== "experiment") url.searchParams.delete("example");
      window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
      window.scrollTo(0, 0);
    }
  }

  function showBootError(error) {
    const overlay = $("#boot-overlay");
    const text = $("#boot-text");
    const retry = $("#boot-retry");
    if (overlay) overlay.classList.remove("is-hidden");
    if (text) {
      const detail = error instanceof ApiError ? error.message : "请确认是通过 start.cmd / start.sh 或 python server.py 启动的本地服务。";
      text.textContent = `无法载入作战室：${detail}`;
    }
    if (retry) retry.hidden = false;
  }

  function hideBoot() {
    const overlay = $("#boot-overlay");
    if (overlay) overlay.classList.add("is-hidden");
  }

  /* ------------------------------------------------------------------------
     Channel assumptions editor + budget input
     ------------------------------------------------------------------------ */

  function displayScaled(value, factor = 1) {
    if (value === null || value === undefined || value === "") return "";
    const n = Number(value);
    return Number.isFinite(n) ? fmtInputNum(n * factor) : "";
  }

  function channelRowHTML(channel, index) {
    const color = safeColor(channel.color, PALETTE[index % PALETTE.length]);
    const active = channel.active !== false;
    const model = channel.cost_model === "cpm" ? "cpm" : "cpc";
    const name = escapeHtml(channel.name || `渠道 ${index + 1}`);
    const isCpc = model === "cpc";
    return `
      <div class="channel-row${active ? "" : " is-off"}" data-channel-id="${escapeHtml(channel.id)}" style="--ch:${color}">
        <div class="ch-main">
          <button type="button" class="switch${active ? " is-on" : ""}" role="switch" aria-checked="${active ? "true" : "false"}" aria-label="启用或停用 ${name}" title="${active ? "点击停用该渠道" : "点击启用该渠道"}" data-action="toggle-active"><span></span></button>
          <span class="ch-swatch" aria-hidden="true"></span>
          <div class="ch-name-block">
            <input class="ch-name-input" data-field="name" type="text" maxlength="40" value="${name}" aria-label="渠道名称" autocomplete="off" spellcheck="false">
            <div class="ch-base-hint" data-role="base-summary">${active ? "等待基准估算…" : "已停用 · 不参与优化"}</div>
          </div>
          <button type="button" class="ch-remove" data-action="remove-channel" aria-label="移除渠道 ${name}" title="移除渠道">×</button>
        </div>
        <label class="ch-field">
          <span class="field-label">基准月预算</span>
          <span class="input-shell"><span class="affix">¥</span><input type="number" min="0" step="1000" inputmode="decimal" data-field="base_budget" value="${fmtInputNum(channel.base_budget)}" aria-label="${name} 基准月预算" autocomplete="off"></span>
        </label>
        <div class="ch-field">
          <span class="field-label">计价模型</span>
          <div class="seg-control" role="group" aria-label="${name} 计价模型">
            <button type="button" class="seg-btn${isCpc ? " is-active" : ""}" data-action="set-model" data-model="cpc" aria-pressed="${isCpc ? "true" : "false"}">CPC</button>
            <button type="button" class="seg-btn${!isCpc ? " is-active" : ""}" data-action="set-model" data-model="cpm" aria-pressed="${!isCpc ? "true" : "false"}">CPM</button>
          </div>
        </div>
        <label class="ch-field">
          <span class="field-label">${isCpc ? "CPC 成本" : "CPM 成本"}</span>
          <span class="input-shell"><span class="affix">¥</span><input type="number" min="0" step="${isCpc ? "0.01" : "0.5"}" inputmode="decimal" data-field="cost" value="${fmtInputNum(channel.cost)}" aria-label="${name} 成本假设" autocomplete="off"></span>
        </label>
        <label class="ch-field">
          <span class="field-label">CTR</span>
          <span class="input-shell"><input type="number" min="0" step="0.1" inputmode="decimal" data-field="ctr" value="${displayScaled(channel.ctr, 100)}" ${isCpc ? "disabled" : ""} aria-label="${name} 点击率（百分比）" ${isCpc ? 'title="CPC 模式不使用 CTR"' : ""} autocomplete="off"><span class="suffix">%</span></span>
        </label>
        <label class="ch-field">
          <span class="field-label">点击转化率</span>
          <span class="input-shell"><input type="number" min="0" step="0.1" inputmode="decimal" data-field="cvr" value="${displayScaled(channel.cvr, 100)}" aria-label="${name} 点击转化率（百分比）" autocomplete="off"><span class="suffix">%</span></span>
        </label>
        <label class="ch-field">
          <span class="field-label">客单价 AOV</span>
          <span class="input-shell"><span class="affix">¥</span><input type="number" min="0" step="10" inputmode="decimal" data-field="aov" value="${fmtInputNum(channel.aov)}" aria-label="${name} 客单价 AOV" autocomplete="off"></span>
        </label>
        <label class="ch-field">
          <span class="field-label">毛利率</span>
          <span class="input-shell"><input type="number" min="0" max="100" step="1" inputmode="decimal" data-field="margin" value="${displayScaled(channel.margin, 100)}" aria-label="${name} 毛利率（百分比）" autocomplete="off"><span class="suffix">%</span></span>
        </label>
        <label class="ch-field">
          <span class="field-label">可拓展空间</span>
          <span class="input-shell"><input type="number" min="0" step="0.1" inputmode="decimal" data-field="headroom" value="${fmtInputNum(channel.headroom)}" aria-label="${name} 可拓展空间（倍）" autocomplete="off"><span class="suffix">×</span></span>
        </label>
      </div>`;
  }

  function renderEditor() {
    const rows = $("#channel-rows");
    if (rows) rows.innerHTML = state.channels.map((channel, index) => channelRowHTML(channel, index)).join("");
    updateStateBudgetMeta();
    renderUnitSourceChips();
    updateUnitSourceState();
  }

  function updateStateBudgetMeta() {
    const active = state.channels.filter((channel) => channel.active);
    const sum = active.reduce((total, channel) => {
      const value = Number(channel.base_budget);
      return total + (Number.isFinite(value) ? value : 0);
    }, 0);
    setText("budget-base-sum", fmtCny(sum, 0));
    setText("budget-channel-count", `${active.length} 个渠道在投`);
    setText("editor-total", fmtCny(sum, 0));
    setText("editor-count", `${active.length} / ${state.channels.length} 在投`);
  }

  function setBudgetInputValue() {
    setValue("budget-input", Number.isFinite(state.totalBudget) ? fmtInputNum(state.totalBudget) : "");
  }

  function handleChannelInput(event) {
    const input = event.target.closest ? event.target.closest("[data-field]") : null;
    const row = input ? input.closest(".channel-row[data-channel-id]") : null;
    if (!input || !row) return;
    const channel = state.channels.find((item) => item.id === row.dataset.channelId);
    if (!channel) return;
    const field = input.dataset.field;
    if (field === "name") {
      channel.name = input.value.slice(0, 40);
      markDirty();
      renderUnitSourceChips();
      schedulePlan(160);
      return;
    }
    const raw = input.value === "" ? NaN : Number(input.value);
    if (field === "cvr" || field === "margin" || field === "ctr") {
      channel[field] = raw / 100;
    } else if (field === "base_budget" || field === "cost" || field === "aov" || field === "headroom") {
      channel[field] = raw;
    } else {
      return;
    }
    markDirty();
    updateStateBudgetMeta();
    schedulePlan(170);
  }

  function handleChannelClick(event) {
    const button = event.target.closest ? event.target.closest("[data-action]") : null;
    const row = button ? button.closest(".channel-row[data-channel-id]") : null;
    if (!button || !row) return;
    const channel = state.channels.find((item) => item.id === row.dataset.channelId);
    if (!channel) return;
    const action = button.dataset.action;
    if (action === "toggle-active") {
      if (channel.active && state.channels.filter((item) => item.active).length <= 1) {
        toast("至少保留一个启用渠道，才能继续优化。", "error");
        return;
      }
      channel.active = !channel.active;
      if (!channel.active && state.selectedCurve === channel.id) state.selectedCurve = firstActiveChannelId();
      markDirty();
      renderEditor();
      schedulePlan(0);
    } else if (action === "set-model") {
      const model = button.dataset.model === "cpm" ? "cpm" : "cpc";
      if (channel.cost_model === model) return;
      channel.cost_model = model;
      if (model === "cpm" && !(Number(channel.ctr) > 0)) channel.ctr = 0.009;
      markDirty();
      renderEditor();
      schedulePlan(0);
    } else if (action === "remove-channel") {
      if (state.channels.length <= 1) {
        toast("至少保留一个渠道；可以用开关停用它。", "error");
        return;
      }
      const index = state.channels.findIndex((item) => item.id === channel.id);
      if (index < 0) return;
      state.channels.splice(index, 1);
      if (state.selectedCurve === channel.id) state.selectedCurve = firstActiveChannelId();
      markDirty();
      renderEditor();
      schedulePlan(0);
      toast(`已移除渠道「${channel.name || channel.id}」。`);
    }
  }

  function addChannel() {
    if (state.channels.length >= MAX_CHANNELS) {
      toast(`最多支持 ${MAX_CHANNELS} 个渠道。`, "error");
      return;
    }
    const ids = new Set(state.channels.map((channel) => channel.id));
    let counter = state.channels.length + 1;
    let id = `custom-${counter}`;
    while (ids.has(id)) { counter += 1; id = `custom-${counter}`; }
    const index = state.channels.length;
    const channel = {
      id,
      name: `新渠道 ${index + 1}`,
      color: PALETTE[index % PALETTE.length],
      active: true,
      cost_model: "cpc",
      cost: 2.5,
      ctr: 0.009,
      cvr: 0.025,
      aov: 250,
      margin: 0.55,
      headroom: 3.0,
      base_budget: 20000,
    };
    state.channels.push(channel);
    if (!state.selectedCurve) state.selectedCurve = id;
    markDirty();
    renderEditor();
    schedulePlan(0);
    toast("已添加渠道「新渠道」，默认假设可直接修改。");
    window.requestAnimationFrame(() => {
      const row = $$("#channel-rows .channel-row").find((item) => item.dataset.channelId === id);
      if (row) {
        row.scrollIntoView({ block: "nearest", inline: "nearest" });
        const nameInput = row.querySelector(".ch-name-input");
        if (nameInput) { nameInput.focus(); nameInput.select(); }
      }
    });
  }

  function handleBudgetInput(event) {
    state.totalBudget = event.target.value === "" ? NaN : Number(event.target.value);
    markDirty();
    schedulePlan(170);
  }

  function handleBudgetShortcut(event) {
    const button = event.target.closest ? event.target.closest("[data-budget-action]") : null;
    if (!button) return;
    const action = button.dataset.budgetAction;
    if (action === "reset") {
      state.totalBudget = state.channels
        .filter((channel) => channel.active)
        .reduce((total, channel) => {
          const value = Number(channel.base_budget);
          return total + (Number.isFinite(value) ? value : 0);
        }, 0);
      state.totalBudget = Math.round(state.totalBudget * 100) / 100;
    } else {
      const factor = action === "raise" ? 1.1 : 0.9;
      const base = Number.isFinite(state.totalBudget) ? state.totalBudget : 0;
      state.totalBudget = Math.max(0, Math.round(base * factor));
    }
    setBudgetInputValue();
    markDirty();
    schedulePlan(0);
  }

  /* ------------------------------------------------------------------------
     Plan error state + recompute
     ------------------------------------------------------------------------ */

  function showPlanError(error) {
    const el = $("#plan-error");
    if (!el) return;
    el.hidden = false;
    el.innerHTML = `<span class="error-mark" aria-hidden="true">!</span><div><strong>这组假设暂时算不出方案</strong><br>${esc(error.message || "请检查输入。")}</div>`;
  }

  function hidePlanError() {
    const el = $("#plan-error");
    if (el) el.hidden = true;
  }

  function setPlanStale(stale) {
    $$(".plan-dependent").forEach((el) => el.classList.toggle("is-stale", stale));
  }

  function planPayload() {
    return {
      scenario_name: state.scenarioName,
      total_budget: toNumOrNull(state.totalBudget),
      channels: state.channels.map((channel) => ({
        id: channel.id,
        name: String(channel.name || channel.id || "未命名渠道").slice(0, 80),
        color: safeColor(channel.color, PALETTE[0]),
        active: channel.active !== false,
        cost_model: channel.cost_model === "cpm" ? "cpm" : "cpc",
        cost: toNumOrNull(channel.cost),
        ctr: toNumOrNull(channel.ctr),
        cvr: toNumOrNull(channel.cvr),
        aov: toNumOrNull(channel.aov),
        margin: toNumOrNull(channel.margin),
        headroom: toNumOrNull(channel.headroom),
        base_budget: toNumOrNull(channel.base_budget),
      })),
    };
  }

  function schedulePlan(delay = 160) {
    window.clearTimeout(timers.plan);
    timers.plan = window.setTimeout(recomputePlanNow, delay);
  }

  async function recomputePlanNow() {
    const seq = ++state.seq.plan;
    setPending("plan", true);
    try {
      const plan = await postJson("/api/allocate", planPayload());
      if (seq !== state.seq.plan) return;
      state.plan = plan;
      state.planError = null;
      hidePlanError();
      setPlanStale(false);
      renderPlanOutputs(plan);
    } catch (error) {
      if (seq !== state.seq.plan) return;
      state.planError = error;
      showPlanError(error);
      setPlanStale(true);
    } finally {
      if (seq === state.seq.plan) setPending("plan", false);
    }
  }

  /* ------------------------------------------------------------------------
     Plan rendering
     ------------------------------------------------------------------------ */

  function setToneClass(element, className) {
    if (!element) return;
    element.classList.remove("pos", "neg");
    if (className) element.classList.add(className);
  }

  function renderKPIs(plan) {
    const totals = plan.totals;
    const opt = totals.optimized;
    const comparisons = plan.comparisons;
    const vsEqual = comparisons.optimized_vs_equal;
    const vsProp = comparisons.optimized_vs_proportional;

    setText("kpi-profit", fmtCny(opt.contribution_profit));
    setText("kpi-profit-sub", `花费 ${fmtCny(opt.spend)} · ROI ${fmtPct(opt.roi, 1)} · ROAS ${fmtX(opt.roas)}`);

    const equalEl = $("#kpi-equal");
    setText("kpi-equal", fmtCnySigned(vsEqual.incremental_gross_profit));
    setToneClass(equalEl, vsEqual.incremental_gross_profit > 0.5 ? "pos" : vsEqual.incremental_gross_profit < -0.5 ? "neg" : "");
    setText("kpi-equal-sub", `增量收入 ${fmtCnySigned(vsEqual.incremental_revenue)} · ${vsEqual.revenue_lift_pct === null ? "收入基线为 ¥0" : `收入 ${fmtPct(vsEqual.revenue_lift_pct / 100, 1, true)}`}`);

    const propEl = $("#kpi-prop");
    setText("kpi-prop", fmtCnySigned(vsProp.incremental_gross_profit));
    setToneClass(propEl, vsProp.incremental_gross_profit > 0.5 ? "pos" : vsProp.incremental_gross_profit < -0.5 ? "neg" : "");
    setText("kpi-prop-sub", `增量收入 ${fmtCnySigned(vsProp.incremental_revenue)} · ${vsProp.revenue_lift_pct === null ? "收入基线为 ¥0" : `收入 ${fmtPct(vsProp.revenue_lift_pct / 100, 1, true)}`}`);

    const reserve = plan.reserve_budget;
    setText("kpi-reserve", fmtCny(reserve, reserve > 0 && reserve < 1 ? 2 : 0));
    let reserveSub;
    if (plan.total_budget <= 0) {
      reserveSub = "总预算为 ¥0，暂无预算可分配";
    } else if (reserve >= 1) {
      reserveSub = `占预算 ${fmtPct(reserve / plan.total_budget, 1)} · 边际毛利已不足 ¥1/元`;
    } else if (plan.budget_binding && plan.shadow_price && plan.shadow_price.gross_marginal_per_yuan !== null) {
      reserveSub = `预算已用尽 · 边际门槛 ${fmtCny(plan.shadow_price.gross_marginal_per_yuan, 2)} 毛利 / ¥`;
    } else {
      reserveSub = "预算基本用尽 · 下一元边际门槛 ≈ ¥1.00 毛利";
    }
    setText("kpi-reserve-sub", reserveSub);
  }

  function renderShift(plan) {
    const active = plan.channels.filter((channel) => channel.active);
    const totals = plan.totals;
    const budget = plan.total_budget;
    const scaleMax = Math.max(
      budget,
      totals.baseline.spend,
      totals.equal.spend,
      totals.proportional.spend,
      totals.optimized.spend,
      1e-9
    );
    const reserve = Math.max(0, plan.reserve_budget || 0);
    const hasCap = totals.baseline.spend > budget + 0.005;

    const legendEl = $("#shift-legend");
    if (legendEl) {
      let legendHtml = active.map((channel) => {
        const color = safeColor(channel.color, PALETTE[0]);
        return `<button type="button" class="legend-btn${state.selectedCurve === channel.id ? " is-active" : ""}" data-legend-channel="${esc(channel.id)}" style="--legend-color:${color}" title="点击查看「${esc(channel.name)}」的响应曲线"><span class="legend-dot" aria-hidden="true"></span>${esc(channel.name)}</button>`;
      }).join("");
      if (reserve >= 1) {
        legendHtml += `<span class="legend-btn legend-static" title="优化方案主动保留、不强行花完的预算"><span class="legend-dot legend-dot-reserve" aria-hidden="true"></span>预留预算</span>`;
      }
      legendEl.innerHTML = legendHtml;
    }

    const mkParts = (field) => active.map((channel) => {
      const metrics = channel[field];
      return {
        value: metrics.spend,
        name: channel.name,
        color: safeColor(channel.color, PALETTE[0]),
        title: `${channel.name}：${fmtCny(metrics.spend)}`,
      };
    });

    const rows = [
      { key: "baseline", name: "基准盘", tag: "CURRENT MIX", spend: totals.baseline.spend, parts: mkParts("base") },
      { key: "equal", name: "等额均分", tag: "EQUAL SPLIT", spend: totals.equal.spend, parts: mkParts("equal") },
      { key: "proportional", name: "按基准比例", tag: "BASE-WEIGHTED", spend: totals.proportional.spend, parts: mkParts("proportional") },
      {
        key: "optimized",
        name: "AdLoom 优化",
        tag: "MARGINAL OPTIMAL",
        spend: totals.optimized.spend + reserve,
        parts: mkParts("optimized").concat(reserve > 0.0001 ? [{
          value: reserve,
          name: "预留",
          color: "transparent",
          reserve: true,
          title: `预留预算：${fmtCny(reserve)}（不强行花完）`,
        }] : []),
      },
    ];

    const html = rows.map((row) => {
      const segments = row.parts.filter((part) => part.value > 0.0001).map((part) => {
        const wp = (part.value / scaleMax) * 100;
        const label = wp >= 11.5
          ? `${shortChannelName(part.name)} ${Math.round(wp)}%`
          : wp >= 6.3 ? `${Math.round(wp)}%` : "";
        const style = part.reserve
          ? `width:${wp.toFixed(4)}%`
          : `width:${wp.toFixed(4)}%;background:${safeColor(part.color, PALETTE[0])}`;
        return `<div class="shift-seg${part.reserve ? " reserve" : ""}" style="${style}" title="${esc(part.title)}">${label}</div>`;
      }).join("");
      const aria = `${row.name}：${row.parts.map((part) => `${part.name} ${fmtCny(part.value)}`).join("；")}`;
      const cap = hasCap
        ? `<span class="cap-marker" style="left:${((budget / scaleMax) * 100).toFixed(4)}%" title="总预算上限 ${fmtCny(budget)}"></span>`
        : "";
      const isOver = row.key !== "optimized" && row.spend > budget + 0.005;
      return `
        <div class="shift-row${row.key === "optimized" ? " is-optimized" : ""}">
          <div class="shift-label"><span class="shift-name">${row.name}</span><span class="shift-tag">${row.tag}</span></div>
          <div class="shift-track-shell">
            <div class="shift-track" role="img" aria-label="${esc(aria)}">${segments}</div>
            ${cap}
          </div>
          <div class="shift-amount${isOver ? " is-over" : ""}" title="${isOver ? "该基线花费超过当前总预算上限" : ""}">${fmtCny(row.spend)}</div>
        </div>`;
    }).join("");
    const barsEl = $("#allocation-bars");
    if (barsEl) {
      barsEl.innerHTML = html;
      barsEl.classList.toggle("has-cap", hasCap);
    }

    const changes = active.map((channel) => ({ name: channel.name, delta: channel.delta.spend }));
    const scales = changes.filter((item) => item.delta > 1).sort((a, b) => b.delta - a.delta);
    const trims = changes.filter((item) => item.delta < -1).sort((a, b) => a.delta - b.delta);
    const sentences = [];
    if (reserve >= 1) sentences.push(`保留 <strong>${fmtCny(reserve)}</strong> 不强行花完`);
    if (scales.length || trims.length) {
      const bits = [];
      if (trims.length) {
        const names = trims.slice(0, 2).map((item) => `${esc(item.name)} <strong>${fmtCnySigned(item.delta)}</strong>`).join("、");
        bits.push(`削减 ${names}${trims.length > 2 ? " 等" : ""}`);
      }
      if (scales.length) {
        const names = scales.slice(0, 2).map((item) => `${esc(item.name)} <strong>${fmtCnySigned(item.delta)}</strong>`).join("、");
        bits.push(`加仓 ${names}${scales.length > 2 ? " 等" : ""}`);
      }
      sentences.push(`${bits.join("，")}，让各渠道的下一元边际回报向同一门槛靠拢`);
    } else if (!sentences.length) {
      sentences.push("当前配置已经接近模型最优，预算不需要明显重排");
    }
    const callout = $("#shift-callout");
    if (callout) {
      callout.innerHTML = `<span class="callout-arrow" aria-hidden="true">→</span><p>${sentences.join("；")}。</p>`;
    }
  }

  function renderComparison(plan) {
    const totals = plan.totals;
    const columns = [
      ["baseline", "基准盘"],
      ["equal", "均分基线"],
      ["proportional", "比例基线"],
      ["optimized", "AdLoom 优化"],
    ];
    const rows = [
      { label: "花费", format: (t) => fmtCny(t.spend) },
      { label: "预计订单", format: (t) => fmtNum(t.orders, 0) },
      { label: "收入", format: (t) => fmtCny(t.revenue) },
      { label: "毛利", format: (t) => fmtCny(t.gross_profit) },
      { label: "贡献利润", format: (t) => fmtCny(t.contribution_profit), key: true },
      { label: "ROAS", format: (t) => fmtX(t.roas) },
      { label: "ROI", format: (t) => fmtPct(t.roi, 1) },
    ];
    const head = columns.map(([key, label]) => `<th scope="col" class="${key === "optimized" ? "col-optimized" : ""}">${label}</th>`).join("");
    const body = rows.map((row) => {
      const cells = columns.map(([key]) => `<td class="${key === "optimized" ? "col-optimized" : ""}">${row.format(totals[key])}</td>`).join("");
      return `<tr class="${row.key ? "is-key" : ""}"><td>${row.label}</td>${cells}</tr>`;
    }).join("");
    const el = $("#comparison-table");
    if (el) el.innerHTML = `<table class="comparison-table"><thead><tr><th scope="col">方案对照</th>${head}</tr></thead><tbody>${body}</tbody></table>`;
  }

  function ensureSelectedCurve(plan) {
    const active = plan.channels.filter((channel) => channel.active);
    if (!active.some((channel) => channel.id === state.selectedCurve)) {
      state.selectedCurve = active.length ? active[0].id : null;
    }
  }

  function updateCurveSelectionUI() {
    $$("[data-legend-channel]").forEach((el) => {
      el.classList.toggle("is-active", el.dataset.legendChannel === state.selectedCurve);
    });
    $$("[data-curve-channel]").forEach((el) => {
      const on = el.dataset.curveChannel === state.selectedCurve;
      el.classList.toggle("is-active", on);
      el.setAttribute("aria-selected", on ? "true" : "false");
    });
  }

  function renderCurveTabs(plan) {
    const active = plan.channels.filter((channel) => channel.active);
    const el = $("#curve-tabs");
    if (!el) return;
    el.innerHTML = active.map((channel) => {
      const color = safeColor(channel.color, PALETTE[0]);
      const on = channel.id === state.selectedCurve;
      return `<button type="button" role="tab" class="channel-pill${on ? " is-active" : ""}" aria-selected="${on ? "true" : "false"}" data-curve-channel="${esc(channel.id)}" style="--pill-color:${color}" title="查看「${esc(channel.name)}」的响应曲线"><span class="pill-dot" aria-hidden="true"></span>${esc(channel.name)}</button>`;
    }).join("");
  }

  function selectCurve(channelId) {
    if (!state.plan) return;
    const channel = state.plan.channels.find((item) => item.id === channelId && item.active);
    if (!channel) return;
    state.selectedCurve = channelId;
    updateCurveSelectionUI();
    renderCurve(state.plan);
    if (!state.isDemo) scheduleSaveDraft();
  }

  function renderCurve(plan) {
    ensureSelectedCurve(plan);
    renderCurveTabs(plan);
    const active = plan.channels.filter((channel) => channel.active);
    const svg = $("#curve-svg");
    if (!svg) return;
    const tooltip = $("#curve-tooltip");
    if (tooltip) tooltip.hidden = true;
    if (!active.length) {
      svg.innerHTML = `<text x="310" y="158" text-anchor="middle">启用至少一个渠道后，这里会显示饱和响应曲线。</text>`;
      setText("curve-caption", "暂无启用渠道。");
      const statsEl = $("#curve-stats");
      if (statsEl) statsEl.innerHTML = "";
      return;
    }
    const channel = active.find((item) => item.id === state.selectedCurve) || active[0];
    const curve = channel.curve;
    const assumptions = channel.assumptions;
    if (!curve || !curve.points || !curve.points.length || !assumptions) return;

    const W = 620;
    const H = 318;
    const ml = 58;
    const mr = 22;
    const mt = 30;
    const mb = 48;
    const pw = W - ml - mr;
    const ph = H - mt - mb;
    const xMax = curve.x_max;
    const rawMax = curve.points[curve.points.length - 1].orders;
    const yd = niceDomain(0, rawMax * 1.03, 4);
    const X = (spend) => ml + (spend / xMax) * pw;
    const Y = (orders) => mt + ph - ((orders - yd.min) / (yd.max - yd.min)) * ph;
    const color = safeColor(channel.color, PALETTE[0]);
    const curveLine = curve.points.map((p, i) => `${i === 0 ? "M" : "L"}${round2(X(p.spend))},${round2(Y(p.orders))}`).join(" ");
    const areaLine = `${curveLine} L${round2(X(xMax))},${round2(Y(0))} L${round2(X(0))},${round2(Y(0))} Z`;
    const parts = [];

    for (const tick of yd.ticks) {
      const y = round2(Y(tick));
      parts.push(`<line class="grid-line" x1="${ml}" y1="${y}" x2="${W - mr}" y2="${y}"/>`);
      parts.push(`<text x="${ml - 10}" y="${round2(Y(tick) + 3.5)}" text-anchor="end">${fmtAxisCount(tick)}</text>`);
    }
    for (let i = 0; i <= 4; i += 1) {
      const spend = (xMax * i) / 4;
      const x = round2(X(spend));
      parts.push(`<line class="grid-line" x1="${x}" y1="${mt}" x2="${x}" y2="${mt + ph}"/>`);
      const anchor = i === 0 ? "start" : i === 4 ? "end" : "middle";
      parts.push(`<text x="${x}" y="${mt + ph + 20}" text-anchor="${anchor}">${fmtAxisCny(spend)}</text>`);
    }
    parts.push(`<line class="axis-line" x1="${ml}" y1="${mt + ph}" x2="${W - mr}" y2="${mt + ph}"/>`);
    parts.push(`<text class="axis-label" x="8" y="17">预计订单</text>`);
    parts.push(`<text class="axis-label" x="${W - mr}" y="${H - 9}" text-anchor="end">渠道花费（元）</text>`);
    parts.push(`<path class="curve-area" d="${areaLine}" fill="${color}" fill-opacity="0.105"/>`);
    parts.push(`<path class="curve-line" d="${curveLine}" stroke="${color}"/>`);

    const baseSpend = channel.base.spend;
    const optSpend = channel.optimized.spend;
    const baseOrders = channel.base.orders;
    const optOrders = channel.optimized.orders;
    const sameSpot = Math.abs(baseSpend - optSpend) < Math.max(1, xMax * 0.0018);

    function marker(xSpend, yOrders, title, fill, stroke, anchor, dashed) {
      const cx = round2(X(xSpend));
      const cy = round2(Y(yOrders));
      const dx = anchor === "end" ? -10 : 10;
      return [
        `<line x1="${cx}" y1="${cy}" x2="${cx}" y2="${round2(Y(0))}" stroke="${stroke}" stroke-opacity="0.32" stroke-width="1" ${dashed ? 'stroke-dasharray="3 4"' : ""}/>`,
        `<circle cx="${cx}" cy="${cy}" r="${fill === color ? 5 : 4.4}" fill="${fill}" stroke="${stroke}" stroke-width="2"/>`,
        `<text class="marker-label" x="${round2(cx + dx)}" y="${round2(cy - 20)}" text-anchor="${anchor}">${title} · ${fmtCny(xSpend)}</text>`,
        `<text class="marker-label sub" x="${round2(cx + dx)}" y="${round2(cy - 6)}" text-anchor="${anchor}">${fmtNum(yOrders, 0)} 单</text>`,
      ].join("");
    }

    let baseAnchor = X(baseSpend) > W - 180 ? "end" : "start";
    let optAnchor = X(optSpend) > W - 180 ? "end" : "start";
    if (!sameSpot && Math.abs(X(optSpend) - X(baseSpend)) < 155) {
      if (X(baseSpend) <= X(optSpend)) {
        if (X(baseSpend) > ml + 118) baseAnchor = "end";
        optAnchor = "start";
      } else {
        baseAnchor = "start";
        if (X(optSpend) > ml + 118) optAnchor = "end";
      }
    }
    if (sameSpot) {
      parts.push(marker(baseSpend, baseOrders, "基准 = 优化", color, "#0b0e11", baseAnchor, false));
    } else {
      parts.push(marker(baseSpend, baseOrders, "基准", "#0d1115", color, baseAnchor, true));
      parts.push(marker(optSpend, optOrders, "优化", color, "#0b0e11", optAnchor, false));
    }

    parts.push(`<rect id="curve-hover-area" x="${ml}" y="${mt}" width="${pw}" height="${ph}" fill="transparent" pointer-events="all" style="cursor:crosshair"/>`);
    parts.push(`<line id="curve-hover-line" class="hover-line" x1="${ml}" y1="${mt}" x2="${ml}" y2="${mt + ph}" visibility="hidden"/>`);
    parts.push(`<circle id="curve-hover-dot" class="hover-dot" cx="${ml}" cy="${mt + ph}" r="4.5" fill="${color}" stroke="#0a0c0f" stroke-width="2" visibility="hidden"/>`);
    svg.innerHTML = parts.join("");
    svg.setAttribute("aria-label", `${channel.name} 响应曲线：横轴为月花费，纵轴为预计订单；基准 ${fmtCny(baseSpend)} 对应 ${fmtNum(baseOrders, 0)} 单，优化 ${fmtCny(optSpend)} 对应 ${fmtNum(optOrders, 0)} 单。`);

    const captionEl = $("#curve-caption");
    if (captionEl) {
      captionEl.innerHTML = `按基准点 <strong>${fmtCny(baseSpend)} → ${fmtNum(baseOrders, 0)} 单</strong> 标定，可拓展空间 <strong>${fmtInputNum(channel.inputs.headroom)}×</strong>；订单上限约 <strong>${fmtNum(assumptions.potential_orders, 0)} 单</strong>，饱和尺度 λ = <strong>${fmtCny(assumptions.saturation_scale)}</strong>。`;
    }

    const baseM = channel.base.marginal_gross_profit_per_yuan;
    const optM = channel.optimized.marginal_gross_profit_per_yuan;
    const statsEl = $("#curve-stats");
    if (statsEl) {
      const baseStat = baseM === null || baseM === undefined ? "" : `
        <div class="curve-stat ${baseM >= 1 ? "is-good" : "is-bad"}">
          <span class="curve-stat-label">基准边际毛利</span>
          <span class="curve-stat-value">${fmtCny(baseM, 2)}<span style="font-family:var(--font-mono);font-size:10px;color:var(--dim)"> /¥</span></span>
          <span class="curve-stat-sub">基准预算处，下一元的增量毛利</span>
        </div>`;
      const optStat = optM === null || optM === undefined ? "" : `
        <div class="curve-stat ${optM >= 1 ? "is-good" : "is-bad"}">
          <span class="curve-stat-label">优化后边际毛利</span>
          <span class="curve-stat-value">${fmtCny(optM, 2)}<span style="font-family:var(--font-mono);font-size:10px;color:var(--dim)"> /¥</span></span>
          <span class="curve-stat-sub">${channel.optimized.spend > 0 ? `边际净 ROI ${fmtPct(channel.optimized.marginal_roi, 1, true)}` : `未获分配 · 下一元净回报 ${fmtCnySigned(channel.optimized.marginal_roi, 2)}`}</span>
        </div>`;
      const shadow = plan.shadow_price || {};
      const threshold = shadow.gross_marginal_per_yuan;
      const thresholdText = threshold === null || threshold === undefined ? "—" : fmtCny(threshold, 2);
      const thresholdSub = threshold === null || threshold === undefined
        ? "总预算为 ¥0"
        : plan.budget_binding
          ? `预算用尽 · 净门槛 ${fmtCnySigned(shadow.net_marginal_per_yuan, 2)}`
          : "预算留有余量 · 新增预算的边际净回报为 ¥0";
      const thresholdStat = `
        <div class="curve-stat ${threshold !== null && threshold !== undefined && threshold > 1.005 ? "is-good" : ""}">
          <span class="curve-stat-label">组合边际门槛</span>
          <span class="curve-stat-value">${thresholdText}<span style="font-family:var(--font-mono);font-size:10px;color:var(--dim)"> /¥</span></span>
          <span class="curve-stat-sub">${thresholdSub}</span>
        </div>`;
      statsEl.innerHTML = baseStat + optStat + thresholdStat;
    }

    const hoverArea = $("#curve-hover-area");
    const hoverLine = $("#curve-hover-line");
    const hoverDot = $("#curve-hover-dot");
    if (hoverArea && hoverLine && hoverDot) {
      const hideHover = () => {
        hoverLine.setAttribute("visibility", "hidden");
        hoverDot.setAttribute("visibility", "hidden");
        if (tooltip) tooltip.hidden = true;
      };
      hoverArea.addEventListener("pointermove", (event) => {
        const rect = svg.getBoundingClientRect();
        if (!rect.width) return;
        const px = ((event.clientX - rect.left) / rect.width) * W;
        const clamped = clamp(px, ml, W - mr);
        const spend = ((clamped - ml) / pw) * xMax;
        const orders = assumptions.potential_orders * (-Math.expm1(-spend / assumptions.saturation_scale));
        const marginal = assumptions.marginal_at_zero * Math.exp(-spend / assumptions.saturation_scale);
        const cx = round2(X(spend));
        const cy = round2(Y(orders));
        hoverLine.setAttribute("x1", cx);
        hoverLine.setAttribute("x2", cx);
        hoverLine.setAttribute("visibility", "visible");
        hoverDot.setAttribute("cx", cx);
        hoverDot.setAttribute("cy", cy);
        hoverDot.setAttribute("visibility", "visible");
        if (tooltip) {
          tooltip.hidden = false;
          tooltip.innerHTML = `<strong>${fmtCny(spend)}</strong><span>${fmtNum(orders, 0)} 单 · 边际毛利 ${fmtCny(marginal, 2)}/¥</span><span class="tt-accent">下一元净回报 ${fmtCnySigned(marginal - 1, 2)}</span>`;
        }
      });
      hoverArea.addEventListener("pointerleave", hideHover);
    }
  }

  /* ------------------------------------------------------------------------
     Warnings + ledger
     ------------------------------------------------------------------------ */

  function warningsHTML(warnings, options = {}) {
    const items = Array.isArray(warnings) ? warnings : [];
    const mark = options.mark || "RISK NOTES";
    const heading = options.heading || "模型提示";
    const cleanTitle = options.cleanTitle || "假设通过一致性检查";
    const cleanCopy = options.cleanCopy || "当前输入没有触发模型提示。仍请记住：这是确定性情景推演，不是市场保证。";
    if (!items.length) {
      return `<div class="warnings-clean"><span class="clean-icon" aria-hidden="true">✓</span><div><div class="clean-title">${esc(cleanTitle)}</div><p class="clean-copy">${esc(cleanCopy)}</p></div></div>`;
    }
    const icons = { danger: "!", warn: "!", info: "i" };
    const counts = { danger: 0, warn: 0, info: 0 };
    items.forEach((item) => { counts[item.severity] = (counts[item.severity] || 0) + 1; });
    const countBits = [];
    if (counts.danger) countBits.push(`严重 ${counts.danger}`);
    if (counts.warn) countBits.push(`警告 ${counts.warn}`);
    if (counts.info) countBits.push(`提示 ${counts.info}`);
    const cards = items.map((item) => `
      <article class="warning-item sev-${esc(item.severity)}">
        <span class="warning-icon" aria-hidden="true">${icons[item.severity] || "i"}</span>
        <div class="warning-copy">
          <div class="warning-title">${esc(item.title)} <span class="warning-code">${esc(item.code)}</span></div>
          <p class="warning-msg">${esc(item.message)}</p>
        </div>
      </article>`).join("");
    return `<div class="warnings-card"><div class="warnings-head"><span class="warnings-title-mark">${esc(mark)}</span><h2>${esc(heading)}</h2><span class="warnings-count">${items.length} 条${countBits.length ? " · " + countBits.join(" / ") : ""}</span></div><div class="warning-list">${cards}</div></div>`;
  }

  function updateEditorHintsFromPlan(plan) {
    const byId = new Map(plan.channels.map((channel) => [channel.id, channel]));
    $$("#channel-rows .channel-row[data-channel-id]").forEach((row) => {
      const channel = byId.get(row.dataset.channelId);
      if (!channel) return;
      const hint = row.querySelector('[data-role="base-summary"]');
      if (!hint) return;
      if (!channel.active) {
        hint.textContent = "已停用 · 不参与优化";
        return;
      }
      hint.textContent = `基准订单 ${fmtNum(channel.base.orders, 0)} · 基准贡献 ${fmtCnySigned(channel.base.contribution_profit)}`;
      hint.title = `基准收入 ${fmtCny(channel.base.revenue)} · 基准 ROAS ${fmtX(channel.base.roas)} · 有效 CPC ${fmtCny(channel.assumptions.effective_cpc, 2)}`;
    });
  }

  function renderLedger(plan) {
    const rows = plan.channels.map((channel) => {
      const color = safeColor(channel.color, PALETTE[0]);
      if (!channel.active) {
        return `
          <tr class="is-off" style="--ch:${color}">
            <td><div class="ledger-channel"><span class="ledger-dot" aria-hidden="true"></span><div><div class="ledger-name">${esc(channel.name)}</div><div class="ledger-sub">已停用 · 不参与本次优化</div></div></div></td>
            <td class="num">${fmtCny(channel.inputs.base_budget)}</td>
            <td class="num cell-muted">—</td><td class="num cell-muted">—</td><td class="num cell-muted">—</td><td class="num cell-muted">—</td><td class="num cell-muted">—</td><td class="num cell-muted">—</td><td class="num cell-muted">—</td><td class="num cell-muted">—</td>
            <td><span class="action-pill action-off">未启用</span></td>
          </tr>`;
      }
      const opt = channel.optimized;
      const inputs = channel.inputs;
      const assumptions = channel.assumptions;
      const delta = channel.delta.spend;
      const deltaClass = delta > 0.5 ? "pos" : delta < -0.5 ? "neg" : "flat";
      const deltaText = Math.abs(delta) < 0.005 ? "±¥0" : fmtCnySigned(delta);
      const assumptionLine = inputs.cost_model === "cpm"
        ? `CPM ¥${fmtInputNum(inputs.cost)} · CTR ${fmtPct(inputs.ctr, 2)} · CVR ${fmtPct(inputs.cvr, 1)}`
        : `CPC ¥${fmtInputNum(inputs.cost)} · CVR ${fmtPct(inputs.cvr, 1)} · AOV ¥${fmtNum(inputs.aov, 0)}`;
      const contribClass = opt.contribution_profit > 0.5 ? "cell-pos" : opt.contribution_profit < -0.5 ? "cell-neg" : "";
      const marginal = opt.marginal_gross_profit_per_yuan;
      const marginalClass = marginal === null || marginal === undefined ? "cell-muted" : marginal >= 1 ? "cell-pos" : "cell-neg";
      const marginalRoi = opt.marginal_roi;
      const marginalRoiClass = marginalRoi === null || marginalRoi === undefined ? "cell-muted" : marginalRoi >= 0 ? "cell-pos" : "cell-neg";
      const cpcTitle = `有效 CPC ${fmtCny(assumptions.effective_cpc, 2)} · 可拓展空间 ${fmtInputNum(inputs.headroom)}× · 保本 ROAS ${fmtX(assumptions.break_even_roas)}`;
      return `
        <tr style="--ch:${color}">
          <td>
            <div class="ledger-channel">
              <span class="ledger-dot" aria-hidden="true"></span>
              <div>
                <div class="ledger-name">${esc(channel.name)}</div>
                <div class="ledger-sub" title="${esc(cpcTitle)}">${assumptionLine}</div>
              </div>
            </div>
          </td>
          <td class="num">${fmtCny(channel.base.spend)}</td>
          <td class="num ledger-budget"><strong>${fmtCny(opt.spend)}</strong><br><span class="ledger-delta ${deltaClass}">${deltaText}</span></td>
          <td class="num">${fmtNum(opt.orders, 0)}</td>
          <td class="num">${fmtCny(opt.revenue)}</td>
          <td class="num">${fmtCny(opt.gross_profit)}</td>
          <td class="num ${contribClass}">${fmtCny(opt.contribution_profit)}</td>
          <td class="num">${fmtX(opt.roas, 2)}</td>
          <td class="num ${marginalClass}">${marginal === null || marginal === undefined ? "—" : fmtCny(marginal, 2)}</td>
          <td class="num ${marginalRoiClass}">${fmtPct(marginalRoi, 1, true)}</td>
          <td><span class="action-pill action-${esc(channel.action.code)}" title="${esc(channel.note)}">${esc(channel.action.label)}</span></td>
        </tr>`;
    }).join("");
    const tbody = $("#ledger-body");
    if (tbody) tbody.innerHTML = rows;
    const totals = plan.totals.optimized;
    const foot = $("#ledger-foot");
    if (foot) {
      foot.innerHTML = `
        <tr>
          <td>合计 · 优化方案</td>
          <td class="num">${fmtCny(plan.sum_base_budget)}</td>
          <td class="num">${fmtCny(totals.spend)}</td>
          <td class="num">${fmtNum(totals.orders, 0)}</td>
          <td class="num">${fmtCny(totals.revenue)}</td>
          <td class="num">${fmtCny(totals.gross_profit)}</td>
          <td class="num cell-pos">${fmtCny(totals.contribution_profit)}</td>
          <td class="num">${fmtX(totals.roas, 2)}</td>
          <td class="num">—</td>
          <td class="num">—</td>
          <td></td>
        </tr>`;
    }
    const note = $("#ledger-note");
    if (note) {
      const reserveText = fmtCny(plan.reserve_budget, plan.reserve_budget > 0 && plan.reserve_budget < 1 ? 2 : 0);
      const bindingText = plan.budget_binding
        ? `预算约束生效：组合边际门槛约 ${fmtCny(plan.shadow_price.gross_marginal_per_yuan, 2)} 毛利 / ¥。`
        : "预算未用尽：额外预算在最优解下不再带来正的净贡献。";
      note.innerHTML = `预算上限 ${fmtCny(plan.total_budget)} · 已分配 ${fmtCny(totals.spend)} · 预留 ${reserveText} · ${bindingText}表格按元显示，优化分配按分取整。`;
    }
  }

  function renderPlanOutputs(plan) {
    ensureSelectedCurve(plan);
    setText("budget-base-sum", fmtCny(plan.sum_base_budget));
    setText("budget-channel-count", `${plan.active_channels} 个渠道在投`);
    setText("editor-total", fmtCny(plan.sum_base_budget));
    renderKPIs(plan);
    renderShift(plan);
    renderComparison(plan);
    renderCurve(plan);
    updateEditorHintsFromPlan(plan);
    const warningsEl = $("#warnings-section");
    if (warningsEl) {
      warningsEl.innerHTML = warningsHTML(plan.warnings, {
        mark: "RISK NOTES",
        heading: "模型提示",
        cleanTitle: "假设通过一致性检查",
        cleanCopy: "当前输入没有触发模型提示。仍请记住：这是确定性情景推演，不是市场保证。",
      });
    }
    renderLedger(plan);
  }

  /* ------------------------------------------------------------------------
     Unit economics panel
     ------------------------------------------------------------------------ */

  function renderUnitSourceChips() {
    const container = $("#unit-source-chips");
    if (!container) return;
    container.innerHTML = state.channels.map((channel, index) => {
      const color = safeColor(channel.color, PALETTE[index % PALETTE.length]);
      const on = state.unitSource === channel.id;
      const off = channel.active === false;
      return `<button type="button" class="source-chip${on ? " is-active" : ""}${off ? " is-off" : ""}" style="--chip-color:${color}" data-unit-source="${esc(channel.id)}" aria-pressed="${on ? "true" : "false"}" title="${off ? "该渠道已停用，仍可带入其成本假设" : "带入该渠道的基准预算与成本假设"}"><span class="source-chip-dot" aria-hidden="true"></span>${esc(channel.name)}</button>`;
    }).join("");
  }

  function updateUnitSourceState() {
    const chips = $$("#unit-source-chips [data-unit-source]");
    let sourceChannel = null;
    if (state.unitSource) {
      sourceChannel = state.channels.find((channel) => channel.id === state.unitSource) || null;
      if (!sourceChannel) state.unitSource = null;
    }
    chips.forEach((chip) => {
      const on = chip.dataset.unitSource === state.unitSource;
      chip.classList.toggle("is-active", on);
      chip.setAttribute("aria-pressed", on ? "true" : "false");
    });
    const note = $("#unit-source-note");
    if (note) {
      note.textContent = sourceChannel
        ? `已带入「${sourceChannel.name}」的基准预算与成本假设；改动任一字段后会脱离该渠道。`
        : "已手动调整，未跟随某个渠道。点击上方渠道可重新带入其基准预算与假设。";
    }
  }

  function syncUnitForm() {
    const u = state.unitInputs;
    if (!u) return;
    setValue("unit-spend", fmtInputNum(u.spend));
    setValue("unit-cost", fmtInputNum(u.cost));
    setValue("unit-ctr", displayScaled(u.ctr, 100));
    setValue("unit-cvr", displayScaled(u.cvr, 100));
    setValue("unit-aov", fmtInputNum(u.aov));
    setValue("unit-margin", displayScaled(u.margin, 100));
    const model = u.cost_model === "cpm" ? "cpm" : "cpc";
    $$("[data-unit-model]").forEach((button) => {
      const on = button.dataset.unitModel === model;
      button.classList.toggle("is-active", on);
      button.setAttribute("aria-pressed", on ? "true" : "false");
    });
    const isCpm = model === "cpm";
    setText("unit-cost-label", isCpm ? "CPM 成本（千次曝光）" : "CPC 成本（每次点击）");
    setText("unit-cost-suffix", isCpm ? "/ 千次曝光" : "/ 点击");
    const ctrInput = $("#unit-ctr");
    if (ctrInput) ctrInput.disabled = !isCpm;
    const ctrField = $("#unit-ctr-field");
    if (ctrField) ctrField.title = isCpm ? "" : "CPC 模式不使用 CTR；切换到 CPM 时会启用。";
  }

  function loadUnitFromChannel(channelId) {
    const channel = state.channels.find((item) => item.id === channelId);
    if (!channel) return;
    state.unitSource = channel.id;
    state.unitInputs = {
      spend: Number(channel.base_budget),
      cost_model: channel.cost_model === "cpm" ? "cpm" : "cpc",
      cost: Number(channel.cost),
      ctr: Number(channel.ctr) > 0 ? Number(channel.ctr) : 0.009,
      cvr: Number(channel.cvr),
      aov: Number(channel.aov),
      margin: Number(channel.margin),
    };
    markDirty();
    syncUnitForm();
    updateUnitSourceState();
    scheduleUnit(0);
  }

  function handleUnitInput(event) {
    const input = event.target.closest ? event.target.closest("input[id^='unit-']") : null;
    if (!input) return;
    const fields = {
      "unit-spend": ["spend", 1],
      "unit-cost": ["cost", 1],
      "unit-ctr": ["ctr", 0.01],
      "unit-cvr": ["cvr", 0.01],
      "unit-aov": ["aov", 1],
      "unit-margin": ["margin", 0.01],
    };
    const entry = fields[input.id];
    if (!entry) return;
    const [field, scale] = entry;
    const raw = input.value === "" ? NaN : Number(input.value);
    state.unitInputs[field] = raw * scale;
    state.unitSource = null;
    updateUnitSourceState();
    markDirty();
    scheduleUnit(170);
  }

  function handleUnitFormClick(event) {
    const button = event.target.closest ? event.target.closest("[data-unit-model]") : null;
    if (!button) return;
    const model = button.dataset.unitModel === "cpm" ? "cpm" : "cpc";
    if (state.unitInputs.cost_model === model) return;
    state.unitInputs.cost_model = model;
    if (model === "cpm" && !(Number(state.unitInputs.ctr) > 0)) state.unitInputs.ctr = 0.009;
    state.unitSource = null;
    markDirty();
    syncUnitForm();
    updateUnitSourceState();
    scheduleUnit(0);
  }

  function unitPayload() {
    const u = state.unitInputs || {};
    const model = u.cost_model === "cpm" ? "cpm" : "cpc";
    return {
      spend: toNumOrNull(u.spend),
      cost_model: model,
      cost: toNumOrNull(u.cost),
      ctr: model === "cpm" ? toNumOrNull(u.ctr) : null,
      cvr: toNumOrNull(u.cvr),
      aov: toNumOrNull(u.aov),
      margin: toNumOrNull(u.margin),
    };
  }

  function scheduleUnit(delay = 160) {
    window.clearTimeout(timers.unit);
    timers.unit = window.setTimeout(recomputeUnitNow, delay);
  }

  async function recomputeUnitNow() {
    const seq = ++state.seq.unit;
    setPending("unit", true);
    try {
      const result = await postJson("/api/unit-economics", unitPayload());
      if (seq !== state.seq.unit) return;
      state.unitResult = result;
      hideInlineError("unit-error");
      const results = $("#unit-results");
      if (results) results.classList.remove("is-stale");
      renderUnitResult(result);
    } catch (error) {
      if (seq !== state.seq.unit) return;
      showInlineError("unit-error", error);
      const results = $("#unit-results");
      if (results) results.classList.add("is-stale");
    } finally {
      if (seq === state.seq.unit) setPending("unit", false);
    }
  }

  function setUnitCardTone(cardId, toneClass) {
    const card = document.getElementById(cardId);
    if (!card) return;
    card.classList.remove("is-good", "is-bad", "is-warn", "is-neutral");
    if (toneClass) card.classList.add(toneClass);
  }

  function renderUnitResult(result) {
    const inputs = result.inputs;
    const zero = result.status === "no_spend";
    const loss = result.status === "loss";
    const profitable = result.status === "profitable";

    setText("unit-kpi-roas", result.roas === null ? "—" : fmtX(result.roas, 2));
    setText("unit-kpi-roas-sub", zero
      ? "月预算为 ¥0，暂无回报率"
      : `保本 ROAS ${fmtX(result.break_even_roas, 2)} · ${result.roas >= result.break_even_roas ? "高于保本线" : "低于保本线"}`);
    setUnitCardTone("unit-roas-card", zero ? "is-neutral" : loss ? "is-bad" : "is-good");

    setText("unit-kpi-roi", result.roi === null ? "—" : fmtPct(result.roi, 1, true));
    setText("unit-kpi-roi-sub", zero
      ? "填入月度预算后计算 ROI"
      : result.roi >= 0
        ? `每投 ¥1，净赚回 ¥${fmtNum(result.roi, 2)}`
        : `每投 ¥1，亏损 ¥${fmtNum(-result.roi, 2)}`);
    setUnitCardTone("unit-roi-card", zero ? "is-neutral" : loss ? "is-bad" : result.roi < 0.15 ? "is-warn" : "is-good");

    setText("unit-kpi-cac", fmtCny(result.cac, 2));
    setText("unit-kpi-cac-sub", `有效 CPC ${fmtCny(inputs.effective_cpc, 2)} ÷ CVR ${fmtPct(inputs.cvr, 2)}`);
    setUnitCardTone("unit-cac-card", "is-neutral");

    setText("unit-kpi-profit-order", fmtCnySigned(result.profit_per_order, 2));
    setText("unit-kpi-profit-order-sub", `单均毛利 ${fmtCny(result.unit_gross_profit, 2)} − CAC ${fmtCny(result.cac, 2)}`);
    setUnitCardTone("unit-profit-order-card", result.profit_per_order > 0 ? "is-good" : result.profit_per_order < 0 ? "is-bad" : "is-warn");

    const statusMap = {
      profitable: { label: "盈利区 · 有正贡献", cls: "is-good" },
      loss: { label: "亏损区 · 需调整", cls: "is-bad" },
      break_even: { label: "盈亏平衡", cls: "is-warn" },
      no_spend: { label: "未投放", cls: "is-warn" },
    };
    const statusInfo = statusMap[result.status] || statusMap.no_spend;
    const pill = $("#unit-status-pill");
    if (pill) {
      pill.className = `status-pill ${statusInfo.cls}`;
      pill.textContent = statusInfo.label;
    }

    const nodes = [];
    nodes.push({ label: "投放花费", value: fmtCny(result.spend), sub: "月度预算" });
    if (inputs.cost_model === "cpm") {
      nodes.push({ label: "曝光次数", value: fmtInt(result.impressions), sub: `CPM ${fmtCny(inputs.cost, 2)} · CTR ${fmtPct(inputs.ctr, 2)}` });
    }
    nodes.push({ label: "有效点击", value: fmtInt(result.clicks), sub: `有效 CPC ${fmtCny(inputs.effective_cpc, 2)}` });
    nodes.push({ label: "成交订单", value: fmtNum(result.orders, 0), sub: `CVR ${fmtPct(inputs.cvr, 2)}` });
    nodes.push({ label: "成交收入", value: fmtCny(result.revenue), sub: `AOV ${fmtCny(inputs.aov, 0)} · ROAS ${fmtX(result.roas, 2)}` });
    nodes.push({
      label: "贡献利润",
      value: fmtCnySigned(result.contribution_profit),
      sub: `毛利 ${fmtCny(result.gross_profit)} − 花费`,
      cls: result.contribution_profit > 0.5 ? "is-highlight" : result.contribution_profit < -0.5 ? "is-loss" : "",
    });
    const funnelEl = $("#unit-funnel");
    if (funnelEl) {
      funnelEl.innerHTML = nodes.map((node, index) => `${index > 0 ? '<div class="funnel-arrow" aria-hidden="true">→</div>' : ""}<div class="funnel-node ${node.cls || ""}"><span class="funnel-node-label">${node.label}</span><span class="funnel-node-value">${node.value}</span><span class="funnel-node-sub">${node.sub}</span></div>`).join("");
    }
    setText("unit-funnel-tag", inputs.cost_model === "cpm" ? "CPM · 曝光 → 点击 → 成交" : "CPC · 点击 → 成交");

    const currentCvr = inputs.cvr;
    const breakEvenCvr = result.break_even_cvr;
    const axisMax = Math.max(currentCvr * 1.35, breakEvenCvr * 1.15, 0.02);
    const bePos = clamp((breakEvenCvr / axisMax) * 100, 0, 100);
    const curPos = clamp((currentCvr / axisMax) * 100, 0, 100);
    const meter = $("#cvr-safety-meter");
    if (meter) {
      meter.innerHTML = `<span class="safety-marker is-be" style="left:${bePos.toFixed(2)}%" title="保本 CVR ${fmtPct(breakEvenCvr, 2)}"></span><span class="safety-marker is-current" style="left:${curPos.toFixed(2)}%" title="当前 CVR ${fmtPct(currentCvr, 2)}"></span>`;
      meter.setAttribute("aria-label", `当前转化率 ${fmtPct(currentCvr, 2)}，保本转化率 ${fmtPct(breakEvenCvr, 2)}。`);
    }
    setText("cvr-safety-labels", `保本 ${fmtPct(breakEvenCvr, 2)} · 当前 ${fmtPct(currentCvr, 2)} · 安全垫 ${fmtPct((currentCvr - breakEvenCvr) / breakEvenCvr, 0, true)}`);

    const roasGood = result.roas !== null && result.roas >= result.break_even_roas;
    const cpcGood = inputs.effective_cpc <= result.max_cpc;
    const cacGood = result.cac <= result.max_cpa;
    const cells = [
      { label: "盈亏平衡 ROAS", value: fmtX(result.break_even_roas, 2), sub: `1 ÷ 毛利率 ${fmtPct(inputs.margin, 1)}`, cls: zero ? "is-strong" : roasGood ? "is-good" : "is-bad" },
      { label: "盈亏平衡 CVR", value: fmtPct(breakEvenCvr, 2), sub: `当前 ${fmtPct(currentCvr, 2)} · ${currentCvr >= breakEvenCvr ? "高于保本线" : "低于保本线"}`, cls: currentCvr >= breakEvenCvr ? "is-good" : "is-bad" },
      { label: "最大可承受 CPC", value: fmtCny(result.max_cpc, 2), sub: `当前有效 CPC ${fmtCny(inputs.effective_cpc, 2)}`, cls: cpcGood ? "is-good" : "is-bad" },
      { label: "最大可承受 CPA", value: fmtCny(result.max_cpa, 2), sub: `当前 CAC ${fmtCny(result.cac, 2)}`, cls: cacGood ? "is-good" : "is-bad" },
      { label: "最大可承受 CPM", value: result.max_cpm === null ? "—" : fmtCny(result.max_cpm, 2), sub: result.max_cpm === null ? "仅 CPM 计价适用" : `当前 CPM ${fmtCny(inputs.cost, 2)}`, cls: result.max_cpm === null ? "is-strong" : inputs.cost <= result.max_cpm ? "is-good" : "is-bad" },
      { label: "单均毛利", value: fmtCny(result.unit_gross_profit, 2), sub: "AOV × 毛利率，未扣广告", cls: "is-strong" },
    ];
    const grid = $("#unit-breakeven-grid");
    if (grid) {
      grid.innerHTML = cells.map((cell) => `<div class="be-cell ${cell.cls}"><span class="be-label">${cell.label}</span><span class="be-value">${cell.value}</span><span class="be-sub">${cell.sub}</span></div>`).join("");
    }

    renderUnitCurve(result);
    const warningsEl = $("#unit-warnings");
    if (warningsEl) {
      warningsEl.innerHTML = warningsHTML(result.warnings, {
        mark: "UNIT NOTES",
        heading: "假设提示",
        cleanTitle: "单元经济假设自洽",
        cleanCopy: "当前没有触发风险提示。仍请核对退货、履约、支付手续费与固定成本是否已经计入毛利率。",
      });
    }
  }

  function renderUnitCurve(result) {
    const svg = $("#unit-curve-svg");
    if (!svg) return;
    const cvrCurve = result.cvr_curve;
    const points = cvrCurve.points;
    if (!points || !points.length) return;
    const W = 620;
    const H = 282;
    const ml = 62;
    const mr = 18;
    const mt = 20;
    const mb = 42;
    const pw = W - ml - mr;
    const ph = H - mt - mb;
    const xMax = cvrCurve.x_max;
    const values = points.map((point) => point.contribution_profit);
    const yd = niceDomain(Math.min(0, ...values), Math.max(0, ...values), 4);
    const X = (v) => ml + (v / xMax) * pw;
    const Y = (v) => mt + ph - ((v - yd.min) / (yd.max - yd.min)) * ph;
    const line = points.map((point, index) => `${index === 0 ? "M" : "L"}${round2(X(point.cvr))},${round2(Y(point.contribution_profit))}`).join(" ");
    const area = `${line} L${round2(X(xMax))},${round2(Y(0))} L${round2(X(0))},${round2(Y(0))} Z`;
    const tone = result.contribution_profit > 0.5 ? "#d7ff4f" : result.contribution_profit < -0.5 ? "#ff7d6e" : "#9aa6ae";
    const parts = [];

    for (const tick of yd.ticks) {
      const y = round2(Y(tick));
      parts.push(`<line class="grid-line" x1="${ml}" y1="${y}" x2="${W - mr}" y2="${y}"/>`);
      parts.push(`<text x="${ml - 10}" y="${round2(y + 3.5)}" text-anchor="end">${fmtAxisCny(tick)}</text>`);
    }
    const cvrDecimals = xMax < 0.05 ? 2 : 1;
    for (let i = 0; i <= 4; i += 1) {
      const cvr = (xMax * i) / 4;
      const x = round2(X(cvr));
      parts.push(`<line class="grid-line" x1="${x}" y1="${mt}" x2="${x}" y2="${mt + ph}"/>`);
      const anchor = i === 0 ? "start" : i === 4 ? "end" : "middle";
      parts.push(`<text x="${x}" y="${mt + ph + 20}" text-anchor="${anchor}">${fmtNum(cvr * 100, cvrDecimals)}%</text>`);
    }
    parts.push(`<line class="axis-line" x1="${ml}" y1="${mt + ph}" x2="${W - mr}" y2="${mt + ph}"/>`);
    parts.push(`<text class="axis-label" x="8" y="15">月度贡献利润</text>`);
    parts.push(`<text class="axis-label" x="${W - mr}" y="${H - 8}" text-anchor="end">点击转化率 CVR</text>`);
    parts.push(`<path d="${area}" fill="${tone}" fill-opacity="0.085" stroke="none"/>`);
    parts.push(`<line class="zero-line" x1="${ml}" y1="${round2(Y(0))}" x2="${W - mr}" y2="${round2(Y(0))}"/>`);
    parts.push(`<text x="${W - mr}" y="${round2(Y(0) - 7)}" text-anchor="end">盈亏平衡线</text>`);
    parts.push(`<path class="curve-line" d="${line}" stroke="${tone}"/>`);

    const be = cvrCurve.break_even_cvr;
    if (be !== null && be !== undefined && be <= xMax) {
      const bx = round2(X(be));
      const anchor = bx > W - 160 ? "end" : "start";
      parts.push(`<line x1="${bx}" y1="${mt}" x2="${bx}" y2="${mt + ph}" stroke="#ffffff" stroke-opacity="0.35" stroke-width="1" stroke-dasharray="3 4"/>`);
      parts.push(`<circle cx="${bx}" cy="${round2(Y(0))}" r="3.8" fill="#0b0e11" stroke="#ffffff" stroke-width="1.7"/>`);
      parts.push(`<text class="marker-label sub" x="${round2(bx + (anchor === "end" ? -7 : 7))}" y="${mt + 14}" text-anchor="${anchor}">保本 ${fmtPct(be, 2)}</text>`);
    }

    const curX = round2(X(result.inputs.cvr));
    const curY = round2(Y(result.contribution_profit));
    const curAnchor = curX > W - 120 ? "end" : "start";
    const curDx = curAnchor === "end" ? -9 : 9;
    parts.push(`<circle cx="${curX}" cy="${curY}" r="5" fill="${tone}" stroke="#0b0e11" stroke-width="2"/>`);
    parts.push(`<text class="marker-label" x="${round2(curX + curDx)}" y="${round2(curY - 13)}" text-anchor="${curAnchor}">当前 ${fmtPct(result.inputs.cvr, 2)}</text>`);
    parts.push(`<text class="marker-label sub" x="${round2(curX + curDx)}" y="${round2(curY + 1)}" text-anchor="${curAnchor}">${fmtCnySigned(result.contribution_profit)}</text>`);
    svg.innerHTML = parts.join("");
    svg.setAttribute("aria-label", `点击转化率敏感度：当前 CVR ${fmtPct(result.inputs.cvr, 2)}，月度贡献利润 ${fmtCnySigned(result.contribution_profit)}，保本 CVR ${fmtPct(result.break_even_cvr, 2)}。`);

    const caption = $("#unit-curve-caption");
    if (caption) {
      const slopePerTenthPp = result.spend * result.unit_gross_profit / result.inputs.effective_cpc * 0.001;
      const beText = result.break_even_cvr <= xMax ? fmtPct(result.break_even_cvr, 2) : `${fmtPct(result.break_even_cvr, 2)}（超出坐标范围）`;
      caption.textContent = `当前 CVR ${fmtPct(result.inputs.cvr, 2)} 时，月度贡献利润 ${fmtCnySigned(result.contribution_profit)}。保本 CVR ${beText}；CVR 每提高 0.1pp，月贡献约 ${fmtCnySigned(slopePerTenthPp)}。`;
    }
  }

  /* ------------------------------------------------------------------------
     Experiment lab
     ------------------------------------------------------------------------ */

  function showInlineError(id, error) {
    const el = document.getElementById(id);
    if (!el) return;
    el.hidden = false;
    el.innerHTML = `<span class="error-mark" aria-hidden="true">!</span><div>${esc(error && error.message ? error.message : "请检查这组输入。")}</div>`;
  }

  function hideInlineError(id) {
    const el = document.getElementById(id);
    if (el) el.hidden = true;
  }

  function renderExpPlanForm() {
    const p = state.expPlanInput;
    if (!p) return;
    setValue("exp-baseline", displayScaled(p.baseline_rate, 100));
    setValue("exp-mde", displayScaled(p.mde_relative, 100));
    setValue("exp-daily", fmtInputNum(p.daily_traffic));
    $$(".exp-alpha-btn").forEach((button) => {
      const on = Number(button.dataset.expAlpha) === Number(p.alpha);
      button.classList.toggle("is-active", on);
      button.setAttribute("aria-pressed", on ? "true" : "false");
    });
    $$(".exp-power-btn").forEach((button) => {
      const on = Number(button.dataset.expPower) === Number(p.power);
      button.classList.toggle("is-active", on);
      button.setAttribute("aria-pressed", on ? "true" : "false");
    });
    updateExpLinkContext();
  }

  function renderExpAnalysisForm() {
    const a = state.expAnalysisInput;
    if (!a) return;
    setValue("exp-control-visitors", fmtInputNum(a.control.visitors));
    setValue("exp-control-conversions", fmtInputNum(a.control.conversions));
    setValue("exp-variant-visitors", fmtInputNum(a.variant.visitors));
    setValue("exp-variant-conversions", fmtInputNum(a.variant.conversions));
    updateExpReadoutSource();
  }

  function updateExpLinkContext() {
    const p = state.expPlanInput || {};
    setText("exp-link-mde", Number.isFinite(Number(p.mde_relative)) ? fmtPct(Number(p.mde_relative), 1) : "—");
    setText("exp-link-power", Number.isFinite(Number(p.power)) ? fmtPct(Number(p.power), 0) : "—");
    setText("exp-link-alpha", Number.isFinite(Number(p.alpha)) ? fmtNum(Number(p.alpha), 2) : "—");
  }

  function updateExpReadoutSource() {
    const label = (state.expAnalysisInput && state.expAnalysisInput.label) || "观察读数";
    setText("exp-readout-source", `${label}${state.isDemo ? " · 虚构数据" : ""}`);
  }

  function handleExpPlanInput(event) {
    const input = event.target.closest ? event.target.closest("input[id^='exp-']") : null;
    if (!input) return;
    const map = {
      "exp-baseline": ["baseline_rate", 0.01],
      "exp-mde": ["mde_relative", 0.01],
      "exp-daily": ["daily_traffic", 1],
    };
    const entry = map[input.id];
    if (!entry) return;
    const [field, scale] = entry;
    const raw = input.value === "" ? NaN : Number(input.value);
    state.expPlanInput[field] = raw * scale;
    markDirty();
    updateExpLinkContext();
    scheduleExpPlan(170);
    scheduleExpAnalysis(170);
  }

  function handleExpPlanClick(event) {
    const alphaButton = event.target.closest ? event.target.closest(".exp-alpha-btn") : null;
    const powerButton = event.target.closest ? event.target.closest(".exp-power-btn") : null;
    if (!alphaButton && !powerButton) return;
    if (alphaButton) state.expPlanInput.alpha = Number(alphaButton.dataset.expAlpha);
    if (powerButton) state.expPlanInput.power = Number(powerButton.dataset.expPower);
    $$(".exp-alpha-btn").forEach((button) => {
      const on = Number(button.dataset.expAlpha) === Number(state.expPlanInput.alpha);
      button.classList.toggle("is-active", on);
      button.setAttribute("aria-pressed", on ? "true" : "false");
    });
    $$(".exp-power-btn").forEach((button) => {
      const on = Number(button.dataset.expPower) === Number(state.expPlanInput.power);
      button.classList.toggle("is-active", on);
      button.setAttribute("aria-pressed", on ? "true" : "false");
    });
    markDirty();
    updateExpLinkContext();
    scheduleExpPlan(0);
    scheduleExpAnalysis(0);
  }

  function handleExpAnalysisInput(event) {
    const input = event.target.closest ? event.target.closest("input[id^='exp-']") : null;
    if (!input) return;
    const map = {
      "exp-control-visitors": ["control", "visitors"],
      "exp-control-conversions": ["control", "conversions"],
      "exp-variant-visitors": ["variant", "visitors"],
      "exp-variant-conversions": ["variant", "conversions"],
    };
    const entry = map[input.id];
    if (!entry) return;
    const [group, field] = entry;
    state.expAnalysisInput[group][field] = input.value === "" ? NaN : Number(input.value);
    state.expAnalysisInput.label = "手动录入的观察数据";
    markDirty();
    updateExpReadoutSource();
    scheduleExpAnalysis(170);
  }

  function applyExpExample(kind, options = {}) {
    const example = state.expExamples && state.expExamples[kind];
    if (!example) return;
    state.expAnalysisInput = {
      control: { ...example.control },
      variant: { ...example.variant },
      label: example.label || "示例读数",
    };
    renderExpAnalysisForm();
    updateExpReadoutSource();
    if (!state.isDemo) scheduleSaveDraft();
    if (!options.silent) scheduleExpAnalysis(options.delay ?? 0);
  }

  function expPlanPayload() {
    const p = state.expPlanInput || {};
    return {
      baseline_rate: toNumOrNull(p.baseline_rate),
      mde_relative: toNumOrNull(p.mde_relative),
      alpha: toNumOrNull(p.alpha),
      power: toNumOrNull(p.power),
      daily_traffic: toNumOrNull(p.daily_traffic),
    };
  }

  function expAnalysisPayload() {
    const a = state.expAnalysisInput || {};
    const p = state.expPlanInput || {};
    return {
      control: { visitors: toNumOrNull(a.control && a.control.visitors), conversions: toNumOrNull(a.control && a.control.conversions) },
      variant: { visitors: toNumOrNull(a.variant && a.variant.visitors), conversions: toNumOrNull(a.variant && a.variant.conversions) },
      alpha: toNumOrNull(p.alpha),
      mde_relative: toNumOrNull(p.mde_relative),
      power: toNumOrNull(p.power),
    };
  }

  function scheduleExpPlan(delay = 160) {
    window.clearTimeout(timers.expPlan);
    timers.expPlan = window.setTimeout(recomputeExpPlanNow, delay);
  }

  function scheduleExpAnalysis(delay = 160) {
    window.clearTimeout(timers.expAnalysis);
    timers.expAnalysis = window.setTimeout(recomputeExpAnalysisNow, delay);
  }

  async function recomputeExpPlanNow() {
    const seq = ++state.seq.expPlan;
    setPending("expPlan", true);
    try {
      const result = await postJson("/api/experiment/plan", expPlanPayload());
      if (seq !== state.seq.expPlan) return;
      state.expPlanResult = result;
      hideInlineError("exp-plan-error");
      const resultEl = $("#exp-plan-result");
      if (resultEl) resultEl.classList.remove("is-stale");
      renderExpPlan(result);
    } catch (error) {
      if (seq !== state.seq.expPlan) return;
      showInlineError("exp-plan-error", error);
      const resultEl = $("#exp-plan-result");
      if (resultEl) resultEl.classList.add("is-stale");
    } finally {
      if (seq === state.seq.expPlan) setPending("expPlan", false);
    }
  }

  async function recomputeExpAnalysisNow() {
    const seq = ++state.seq.expAnalysis;
    setPending("expAnalysis", true);
    try {
      const result = await postJson("/api/experiment/analyze", expAnalysisPayload());
      if (seq !== state.seq.expAnalysis) return;
      state.expAnalysisResult = result;
      hideInlineError("exp-analysis-error");
      const resultEl = $("#exp-readout-result");
      if (resultEl) resultEl.classList.remove("is-stale");
      renderExpAnalysis(result);
    } catch (error) {
      if (seq !== state.seq.expAnalysis) return;
      showInlineError("exp-analysis-error", error);
      const resultEl = $("#exp-readout-result");
      if (resultEl) resultEl.classList.add("is-stale");
    } finally {
      if (seq === state.seq.expAnalysis) setPending("expAnalysis", false);
    }
  }

  function renderExpPlan(result) {
    setText("exp-n-per-arm", fmtInt(result.n_per_arm));
    setText("exp-total-sample", fmtInt(result.total_sample));
    setText("exp-duration", fmtInt(result.recommended_days));
    setText("exp-duration-unit", `天 · 补齐 ${result.recommended_weeks} 个自然周`);
    const facts = [
      `<span class="fact-chip is-accent">相对提升目标 <strong>${fmtSignedNum(result.mde_relative * 100, 1, "%")}</strong> · 绝对 <strong>${fmtSignedNum(result.mde_absolute * 100, 2, "pp")}</strong></span>`,
      `<span class="fact-chip">实际功效 <strong>${fmtPct(result.power_at_planned_n, 1)}</strong></span>`,
      `<span class="fact-chip">每组日均流量 <strong>${fmtInt(result.daily_traffic_per_arm)}</strong> 人</span>`,
      `<span class="fact-chip">原始估计 <strong>${fmtInt(result.duration_days)}</strong> 天 → 补齐完整周 <strong>${fmtInt(result.recommended_days)}</strong> 天</span>`,
    ];
    if (result.warnings && result.warnings.length) {
      facts.push(`<span class="fact-chip is-warn">${result.warnings.length} 条设计提醒</span>`);
    }
    const factsEl = $("#exp-plan-facts");
    if (factsEl) factsEl.innerHTML = facts.join("");
    const warningsEl = $("#exp-plan-warnings");
    if (warningsEl) {
      warningsEl.innerHTML = result.warnings && result.warnings.length
        ? warningsHTML(result.warnings, { mark: "DESIGN NOTES", heading: "设计提醒" })
        : "";
    }
    const note = $("#exp-power-note");
    if (note) note.textContent = `每组 ${fmtInt(result.n_per_arm)} 人 · 目标功效 ${fmtPct(result.power, 0)}`;
    renderPowerCurve(result);
  }

  function renderPowerCurve(result) {
    const svg = $("#exp-power-svg");
    if (!svg) return;
    const curve = result.power_curve;
    const points = curve && curve.points ? curve.points : [];
    if (!points.length) {
      svg.innerHTML = `<text x="340" y="150" text-anchor="middle">当前基线接近 100%，功效曲线不可用。</text>`;
      return;
    }
    const W = 680;
    const H = 300;
    const ml = 52;
    const mr = 24;
    const mt = 20;
    const mb = 44;
    const pw = W - ml - mr;
    const ph = H - mt - mb;
    const xMin = curve.min_lift * 100;
    const xMax = curve.max_lift * 100;
    const X = (v) => ml + ((v - xMin) / (xMax - xMin)) * pw;
    const Y = (p) => mt + ph - clamp(p, 0, 1) * ph;
    const parts = [];

    for (const tick of [0, 0.25, 0.5, 0.75, 1]) {
      const y = round2(Y(tick));
      parts.push(`<line class="grid-line" x1="${ml}" y1="${y}" x2="${W - mr}" y2="${y}"/>`);
      parts.push(`<text x="${ml - 10}" y="${round2(y + 3.5)}" text-anchor="end">${Math.round(tick * 100)}%</text>`);
    }
    const liftDecimals = (xMax - xMin) < 8 ? 2 : 1;
    for (let i = 0; i <= 4; i += 1) {
      const lift = xMin + ((xMax - xMin) * i) / 4;
      const x = round2(X(lift));
      parts.push(`<line class="grid-line" x1="${x}" y1="${mt}" x2="${x}" y2="${mt + ph}"/>`);
      const anchor = i === 0 ? "start" : i === 4 ? "end" : "middle";
      parts.push(`<text x="${x}" y="${mt + ph + 20}" text-anchor="${anchor}">+${fmtNum(lift, liftDecimals)}%</text>`);
    }
    parts.push(`<line class="axis-line" x1="${ml}" y1="${mt + ph}" x2="${W - mr}" y2="${mt + ph}"/>`);
    parts.push(`<text class="axis-label" x="8" y="14">统计功效</text>`);
    parts.push(`<text class="axis-label" x="${W - mr}" y="${H - 8}" text-anchor="end">相对提升 MDE</text>`);

    const line = points.map((point, index) => `${index === 0 ? "M" : "L"}${round2(X(point.relative_lift * 100))},${round2(Y(point.power))}`).join(" ");
    const area = `${line} L${round2(X(xMax))},${round2(Y(0))} L${round2(X(xMin))},${round2(Y(0))} Z`;
    parts.push(`<path d="${area}" fill="#d7ff4f" fill-opacity="0.06" stroke="none"/>`);

    const targetY = round2(Y(result.power));
    parts.push(`<line class="target-line" x1="${ml}" y1="${targetY}" x2="${W - mr}" y2="${targetY}"/>`);
    parts.push(`<text x="${W - mr - 5}" y="${round2(targetY - 6)}" text-anchor="end">目标 ${fmtPct(result.power, 0)}</text>`);
    const plannedX = round2(X(result.mde_relative * 100));
    parts.push(`<line x1="${plannedX}" y1="${mt}" x2="${plannedX}" y2="${mt + ph}" stroke="#6edcff" stroke-opacity="0.32" stroke-width="1" stroke-dasharray="3 4"/>`);
    parts.push(`<path class="curve-line" d="${line}" stroke="#d7ff4f"/>`);

    const pointY = round2(Y(result.power_at_planned_n));
    const labelAnchor = plannedX > W - 145 ? "end" : "start";
    const labelDx = labelAnchor === "end" ? -10 : 10;
    parts.push(`<circle cx="${plannedX}" cy="${pointY}" r="5.5" fill="#d7ff4f" stroke="#0b0e11" stroke-width="2"/>`);
    parts.push(`<text class="marker-label" x="${round2(plannedX + labelDx)}" y="${round2(Math.max(mt + 12, pointY - 14))}" text-anchor="${labelAnchor}">计划 MDE ${fmtPct(result.mde_relative, 1)}</text>`);
    parts.push(`<text class="marker-label sub" x="${round2(plannedX + labelDx)}" y="${round2(Math.max(mt + 25, pointY))}" text-anchor="${labelAnchor}">功效 ${fmtPct(result.power_at_planned_n, 1)}</text>`);
    svg.innerHTML = parts.join("");
    svg.setAttribute("aria-label", `功效曲线：基线转化率 ${fmtPct(result.baseline_rate, 2)}，每组 ${fmtInt(result.n_per_arm)} 人；检测 ${fmtPct(result.mde_relative, 1)} 的相对提升时，实际功效约 ${fmtPct(result.power_at_planned_n, 1)}。`);
  }

  function renderExpAnalysis(result) {
    const verdict = $("#exp-verdict");
    if (verdict) {
      let tone = "neutral";
      let icon = "≈";
      let kicker = "NOT SIGNIFICANT · 尚未发现差异";
      if (result.status === "significant") {
        if (result.winner === "variant") { tone = "good"; icon = "↑"; kicker = "SIGNIFICANT · 变体胜出"; }
        else if (result.winner === "control") { tone = "bad"; icon = "↓"; kicker = "SIGNIFICANT · 变体落后"; }
        else { tone = "warn"; icon = "✓"; kicker = "SIGNIFICANT"; }
      } else if (result.status === "underpowered") {
        tone = "warn";
        icon = "…";
        kicker = "UNDERPOWERED · 样本不足";
      }
      verdict.dataset.tone = tone;
      verdict.dataset.status = result.status;
      verdict.dataset.winner = result.winner || "";
      verdict.innerHTML = `<span class="verdict-icon" aria-hidden="true">${icon}</span><div class="verdict-copy"><div class="verdict-kicker">${esc(kicker)}</div><h3 class="verdict-headline">${esc(result.headline)}</h3><p class="verdict-msg">${esc(result.state_message)}</p></div>`;
    }

    const significantGood = result.significant && result.winner === "variant";
    const significantBad = result.significant && result.winner === "control";
    const relativeText = result.relative_lift_pct === null || result.relative_lift_pct === undefined
      ? "—"
      : fmtSignedNum(result.relative_lift_pct, 1, "%");
    const metrics = [
      {
        label: "相对提升",
        value: relativeText,
        sub: "变体 B 相对对照 A",
        cls: result.significant ? (result.relative_lift_pct >= 0 ? "is-good" : "is-bad") : "is-neutral",
      },
      {
        label: "绝对提升",
        value: fmtSignedNum(result.absolute_lift_pp, 2, "pp"),
        sub: `${fmtPct(result.control.rate, 2)} → ${fmtPct(result.variant.rate, 2)}`,
        cls: "is-neutral",
      },
      {
        label: "z 统计量",
        value: fmtSignedNum(result.z_statistic, 2, ""),
        sub: "双侧 · 合并比例标准误",
        cls: "is-neutral",
      },
      {
        label: "p 值",
        value: fmtPValue(result.p_value),
        sub: `α = ${fmtNum(result.alpha, 2)} · ${result.significant ? "统计显著" : "不显著"}`,
        cls: result.significant ? (result.winner === "control" ? "is-bad" : "is-good") : "is-neutral",
      },
      {
        label: `${Math.round(result.confidence_level * 100)}% 置信区间`,
        value: `[${fmtSignedNum(result.ci_lower_pp, 2, "pp")}, ${fmtSignedNum(result.ci_upper_pp, 2, "pp")}]`,
        sub: "绝对差 · Wald 区间",
        cls: result.ci_lower_pp > 0 ? "is-good" : result.ci_upper_pp < 0 ? "is-bad" : "is-neutral",
      },
    ];
    const metricsEl = $("#exp-metrics");
    if (metricsEl) {
      metricsEl.innerHTML = metrics.map((metric) => `<div class="exp-metric ${metric.cls}"><span class="exp-metric-label">${esc(metric.label)}</span><span class="exp-metric-value">${esc(metric.value)}</span><span class="exp-metric-sub">${esc(metric.sub)}</span></div>`).join("");
    }

    renderForestPlot(result);
    renderRateBars(result);
    renderSampleProgress(result);

    const warningsEl = $("#exp-analysis-warnings");
    if (warningsEl) {
      const hiddenCodes = new Set(["UNDERPOWERED", "SIGNIFICANT_UNDERPLANNED"]);
      const filtered = (result.warnings || []).filter((warning) => !hiddenCodes.has(warning.code));
      warningsEl.innerHTML = filtered.length
        ? warningsHTML(filtered, { mark: "READOUT CHECKS", heading: "读数体检" })
        : "";
    }
  }

  function renderForestPlot(result) {
    const svg = $("#exp-forest-svg");
    if (!svg) return;
    const W = 680;
    const H = 214;
    const ml = 28;
    const mr = 28;
    const railY = 97;
    const pw = W - ml - mr;
    const lower = Math.min(0, result.ci_lower_pp);
    const upper = Math.max(0, result.ci_upper_pp);
    const spread = Math.max(upper - lower, 0.02);
    const domain = niceDomain(lower - spread * 0.14, upper + spread * 0.14, 5);
    const X = (v) => ml + ((v - domain.min) / (domain.max - domain.min)) * pw;
    let color = "#8fa1ad";
    if (result.status === "significant") color = result.winner === "variant" ? "#d7ff4f" : "#ff7d6e";
    else if (result.status === "underpowered") color = "#ffb454";
    const parts = [];
    for (const tick of domain.ticks) {
      const x = round2(X(tick));
      parts.push(`<line class="grid-line" x1="${x}" y1="18" x2="${x}" y2="${railY + 34}"/>`);
      const label = Math.abs(tick) < 1e-9 ? "0" : fmtSignedNum(tick, Math.abs(tick) < 1 ? 2 : 1, "");
      parts.push(`<text x="${x}" y="${railY + 56}" text-anchor="middle">${label}</text>`);
    }
    parts.push(`<line class="zero-line" x1="${round2(X(0))}" y1="18" x2="${round2(X(0))}" y2="${railY + 34}" stroke-opacity="0.7"/>`);
    parts.push(`<text class="axis-label" x="${W - mr}" y="${H - 8}" text-anchor="end">绝对提升（百分点, pp）</text>`);
    parts.push(`<line x1="${ml}" y1="${railY}" x2="${W - mr}" y2="${railY}" stroke="rgba(255,255,255,.12)" stroke-width="1"/>`);
    parts.push(`<line x1="${round2(X(result.ci_lower_pp))}" y1="${railY}" x2="${round2(X(result.ci_upper_pp))}" y2="${railY}" stroke="${color}" stroke-opacity="0.82" stroke-width="9" stroke-linecap="round"/>`);
    const px = round2(X(result.absolute_lift_pp));
    parts.push(`<circle cx="${px}" cy="${railY}" r="7" fill="${color}" stroke="#0b0e11" stroke-width="2.2"/>`);
    const anchor = px > W - 155 ? "end" : px < ml + 75 ? "start" : "middle";
    const dx = anchor === "end" ? 8 : anchor === "start" ? -8 : 0;
    parts.push(`<text class="marker-label" x="${round2(px + dx)}" y="${railY - 22}" text-anchor="${anchor}">观测差 ${fmtSignedNum(result.absolute_lift_pp, 2, "pp")}</text>`);
    parts.push(`<text class="marker-label sub" x="${round2(px + dx)}" y="${railY + 27}" text-anchor="${anchor}">${Math.round(result.confidence_level * 100)}% CI [${fmtSignedNum(result.ci_lower_pp, 2, "pp")}, ${fmtSignedNum(result.ci_upper_pp, 2, "pp")}]</text>`);
    svg.innerHTML = parts.join("");
    svg.setAttribute("aria-label", `绝对提升 ${fmtSignedNum(result.absolute_lift_pp, 2, "个百分点")}，${Math.round(result.confidence_level * 100)}% 置信区间从 ${fmtSignedNum(result.ci_lower_pp, 2, "")} 到 ${fmtSignedNum(result.ci_upper_pp, 2, " 个百分点")}。`);
    const note = $("#exp-forest-note");
    if (note) note.textContent = `${Math.round(result.confidence_level * 100)}% CI · 含 0 即不显著`;
  }

  function renderRateBars(result) {
    const el = $("#exp-rate-bars");
    if (!el) return;
    const a = result.control.rate;
    const b = result.variant.rate;
    const maxRate = Math.max(a, b, 0.0001);
    const widthA = clamp((a / maxRate) * 100, a > 0 ? 1 : 0, 100);
    const widthB = clamp((b / maxRate) * 100, b > 0 ? 1 : 0, 100);
    el.innerHTML = `
      <div class="rate-row">
        <span class="rate-name">对照 A<small>CONTROL</small></span>
        <div class="rate-track" role="img" aria-label="对照组转化率 ${fmtPct(a, 2)}"><div class="rate-fill a" style="width:${widthA.toFixed(2)}%"></div></div>
        <span class="rate-value">${fmtPct(a, 2)}</span>
      </div>
      <div class="rate-row">
        <span class="rate-name">变体 B<small>VARIANT</small></span>
        <div class="rate-track" role="img" aria-label="实验组转化率 ${fmtPct(b, 2)}"><div class="rate-fill b" style="width:${widthB.toFixed(2)}%"></div></div>
        <span class="rate-value">${fmtPct(b, 2)}</span>
      </div>
      <div class="rate-foot"><span>样本 A ${fmtInt(result.control.visitors)} · B ${fmtInt(result.variant.visitors)}</span><span>绝对差 ${fmtSignedNum(result.absolute_lift_pp, 2, "pp")}</span></div>`;
    const note = $("#exp-rates-note");
    if (note) note.textContent = `A ${fmtPct(a, 2)} · B ${fmtPct(b, 2)}`;
  }

  function renderSampleProgress(result) {
    const el = $("#exp-sample-progress");
    if (!el) return;
    const planning = result.planning;
    if (!planning) {
      el.innerHTML = "";
      el.className = "sample-progress-wrap";
      return;
    }
    const met = Boolean(planning.planned_sample_met);
    el.className = `sample-progress-wrap ${met ? "is-met" : "is-short"}`;
    const progress = clamp(planning.sample_progress * 100, 0, 100);
    el.innerHTML = `
      <div class="sample-progress-head">
        <span>每组样本进度 <strong>${fmtInt(planning.observed_min_arm)} / ${fmtInt(planning.required_n_per_arm)}</strong></span>
        <span>当前功效 <strong>${fmtPct(planning.achieved_power_for_planned_mde, 0)}</strong> → 目标 <strong>${fmtPct(planning.target_power, 0)}</strong></span>
      </div>
      <div class="progress-track" role="progressbar" aria-label="每组样本进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${progress.toFixed(0)}"><div class="progress-fill" style="width:${progress.toFixed(1)}%"></div></div>
      <div class="sample-progress-sub">按对照组观察率 ${fmtPct(planning.planning_baseline_rate, 2)} 与计划相对提升 ${fmtPct(planning.mde_relative, 1)} 计算：每组需要 ${fmtInt(planning.required_n_per_arm)} 位访客，才达到 ${fmtPct(planning.target_power, 0)} 的目标功效。${met ? "已达到计划样本量。" : "未达到前，不显著只能说明“还不能下结论”。"}</div>`;
  }

  /* ------------------------------------------------------------------------
     Full-form state, demo reset, exports, event wiring, boot
     ------------------------------------------------------------------------ */

  function renderAllForms() {
    setBudgetInputValue();
    renderEditor();
    syncUnitForm();
    renderExpPlanForm();
    renderExpAnalysisForm();
    updateChromeLabels();
    updateUnitSourceState();
    updateExpLinkContext();
    updateExpReadoutSource();
  }

  function clearAllErrors() {
    hidePlanError();
    setPlanStale(false);
    hideInlineError("unit-error");
    hideInlineError("exp-plan-error");
    hideInlineError("exp-analysis-error");
    const unitResults = $("#unit-results");
    if (unitResults) unitResults.classList.remove("is-stale");
    const planResult = $("#exp-plan-result");
    if (planResult) planResult.classList.remove("is-stale");
    const readoutResult = $("#exp-readout-result");
    if (readoutResult) readoutResult.classList.remove("is-stale");
  }

  function clearRecomputeTimers() {
    window.clearTimeout(timers.plan);
    window.clearTimeout(timers.unit);
    window.clearTimeout(timers.expPlan);
    window.clearTimeout(timers.expAnalysis);
  }

  async function applyDemo(demo, exampleKey = null, options = {}) {
    clearRecomputeTimers();
    loadDemoIntoState(demo, exampleKey);
    renderAllForms();
    clearAllErrors();
    await Promise.all([
      recomputePlanNow(),
      recomputeUnitNow(),
      recomputeExpPlanNow(),
      recomputeExpAnalysisNow(),
    ]);
    if (options.toastMessage) toast(options.toastMessage);
  }

  async function handleDemoButton() {
    if (!state.demo) return;
    const button = $("#btn-demo");
    if (button) button.disabled = true;
    try {
      await applyDemo(state.demo, null, { toastMessage: "已载入虚构演示方案「澄野生活」。" });
      removeDraft();
      updateChromeLabels();
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function exportReport(format) {
    const button = format === "csv" ? $("#btn-export-csv") : $("#btn-export-md");
    if (!button || button.disabled) return;
    const original = button.innerHTML;
    button.disabled = true;
    button.textContent = "正在生成…";
    try {
      const payload = { ...planPayload(), format };
      let response;
      try {
        response = await fetch("/api/export", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
      } catch (error) {
        throw new ApiError("无法连接本地服务，导出失败。");
      }
      if (!response.ok) {
        let message = `导出失败（HTTP ${response.status}）`;
        try {
          const data = await response.json();
          if (data && data.error && data.error.message) message = data.error.message;
        } catch (error) { /* keep default */ }
        throw new ApiError(message, response.status);
      }
      const blob = await response.blob();
      let filename = format === "csv" ? "adloom-plan.csv" : "adloom-plan.md";
      const disposition = response.headers.get("Content-Disposition") || "";
      const match = /filename="?([^";]+)"?/i.exec(disposition);
      if (match) filename = match[1];
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.style.display = "none";
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 2000);
      toast(`已生成 ${filename}`);
    } catch (error) {
      toast(error.message || "导出失败，请检查输入。", "error");
    } finally {
      button.disabled = false;
      button.innerHTML = original;
    }
  }

  function bindStaticEvents() {
    const tabs = $$(".tab");
    tabs.forEach((button, index) => {
      button.addEventListener("click", () => switchTab(button.dataset.tab));
      button.addEventListener("keydown", (event) => {
        let next = null;
        if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
        else if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
        else if (event.key === "Home") next = 0;
        else if (event.key === "End") next = tabs.length - 1;
        if (next === null) return;
        event.preventDefault();
        tabs[next].focus();
        switchTab(tabs[next].dataset.tab);
      });
    });

    $("#btn-demo").addEventListener("click", handleDemoButton);
    $("#btn-export-csv").addEventListener("click", () => exportReport("csv"));
    $("#btn-export-md").addEventListener("click", () => exportReport("markdown"));
    $("#budget-input").addEventListener("input", handleBudgetInput);
    $(".budget-shortcuts").addEventListener("click", handleBudgetShortcut);

    $("#channel-rows").addEventListener("input", handleChannelInput);
    $("#channel-rows").addEventListener("click", handleChannelClick);
    $("#btn-add-channel").addEventListener("click", addChannel);

    $("#shift-legend").addEventListener("click", (event) => {
      const button = event.target.closest ? event.target.closest("[data-legend-channel]") : null;
      if (button) selectCurve(button.dataset.legendChannel);
    });
    $("#curve-tabs").addEventListener("click", (event) => {
      const button = event.target.closest ? event.target.closest("[data-curve-channel]") : null;
      if (button) selectCurve(button.dataset.curveChannel);
    });

    $("#unit-source-chips").addEventListener("click", (event) => {
      const button = event.target.closest ? event.target.closest("[data-unit-source]") : null;
      if (button) loadUnitFromChannel(button.dataset.unitSource);
    });
    $("#unit-form").addEventListener("input", handleUnitInput);
    $("#unit-form").addEventListener("click", handleUnitFormClick);

    ["exp-baseline", "exp-mde", "exp-daily"].forEach((id) => {
      const input = document.getElementById(id);
      if (input) input.addEventListener("input", handleExpPlanInput);
    });
    $$(".exp-alpha-btn, .exp-power-btn").forEach((button) => {
      button.addEventListener("click", handleExpPlanClick);
    });
    ["exp-control-visitors", "exp-control-conversions", "exp-variant-visitors", "exp-variant-conversions"].forEach((id) => {
      const input = document.getElementById(id);
      if (input) input.addEventListener("input", handleExpAnalysisInput);
    });
    $$(".exp-example-btn").forEach((button) => {
      button.addEventListener("click", () => applyExpExample(button.dataset.example));
    });
    $("#boot-retry").addEventListener("click", () => window.location.reload());
  }

  async function init() {
    try {
      bindStaticEvents();
      const demo = await apiJson("/api/demo", { method: "GET" });
      state.demo = demo;
      const params = new URLSearchParams(window.location.search);
      const ignoreDraft = params.has("fresh") || params.has("demo") || params.has("example");
      const draft = ignoreDraft ? null : readDraft();
      let exampleKey = params.get("example");
      if (exampleKey !== "significant" && exampleKey !== "underpowered") exampleKey = null;
      let hydrated = false;
      if (draft && hydrateDraft(draft, demo)) hydrated = true;
      if (!hydrated) loadDemoIntoState(demo, exampleKey);
      renderAllForms();
      clearAllErrors();
      const requestedTab = params.get("tab");
      if (requestedTab && TAB_PANELS[requestedTab]) switchTab(requestedTab, { initial: true });
      await Promise.all([
        recomputePlanNow(),
        recomputeUnitNow(),
        recomputeExpPlanNow(),
        recomputeExpAnalysisNow(),
      ]);
      state.initialized = true;
      hideBoot();
    } catch (error) {
      showBootError(error);
    }
  }

  init();
})();
