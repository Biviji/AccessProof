const state = { config: null, scenarios: [], baselines: [], runId: null, result: null, poll: null, timer: null };

const STAGES = [
  { module: 1, label: "Mouse run" },
  { module: 2, label: "Keyboard run" },
  { module: 3, label: "Screen reader view" },
  { module: 4, label: "Baseline comparison" },
  { module: 5, label: "Evidence" },
];

const BASELINE_HINTS = {
  auto: "Compares with the saved baseline. If there is none, the first passing run becomes the baseline.",
  save: "Replaces the baseline with this run, whatever the result.",
  compare: "Compares with the saved baseline and never changes it.",
};

const TABS = ["overview", "steps", "changes", "evidence", "reader"];

const $ = (id) => document.getElementById(id);

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

function status(value, text) {
  const label = text || String(value).toUpperCase();
  const icon = value === "pass" ? "✓" : value === "fail" || value === "critical" ? "✕" : value === "skipped" ? "–" : "!";
  return h("span", { class: `status ${value}` }, h("span", { "aria-hidden": "true" }, icon), label);
}

async function api(path, options = {}) {
  const response = await fetch(path, { headers: { "content-type": "application/json" }, ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
  return data;
}

function artifact(path) {
  return path ? `/artifacts/${state.result.id}/${path}` : "";
}

function siteLabel(url) {
  const match = (url || "").match(/\/demo\/v(\d)\//);
  if (match) return `Version ${match[1]}`;
  try { return new URL(url).host.replace(/^www\./, ""); } catch { return url || "the site"; }
}

function scenarioTitle(name) {
  const scenario = state.scenarios.find((s) => s.name === name);
  return ((scenario && scenario.title) || name).replace(/\s*\([^)]*\)\s*$/, "");
}

function timeLabel(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  const today = new Date().toDateString() === date.toDateString();
  return today
    ? `Today, ${date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`
    : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function name(el) {
  return el ? el.aria_label || el.label || el.text || el.placeholder || el.name || el.id || `unnamed ${el.tag}` : "";
}

function llmName() {
  return state.config.llm_label.split(" · ")[0];
}

function finder(method) {
  if (!method) return "";
  if (method.startsWith("llm")) return `found by ${llmName()}${method.includes("cached") ? " (reused)" : ""}`;
  return "found by text match";
}

function isDemo(scenario) {
  return scenario && scenario.url.startsWith("/");
}

async function init() {
  const [config, scenarios] = await Promise.all([api("/api/config"), api("/api/scenarios")]);
  state.config = config;
  state.scenarios = scenarios;

  const pill = $("llm-pill");
  pill.classList.add(config.llm_enabled ? "on" : "off");
  $("llm-text").textContent = config.llm_enabled ? `LLM: ${config.llm_label}` : "LLM off: using text matching";
  pill.title = config.llm_enabled ? config.llm_label : config.llm_status;

  const select = $("scenario");
  for (const s of scenarios) select.append(h("option", { value: s.name }, s.title || s.name));
  select.addEventListener("change", () => { renderSites(); renderBaselineBox(); });

  $("url").addEventListener("input", () => {
    const custom = document.querySelector('input[name="site"][value="custom"]');
    if (custom) custom.checked = true;
    $("url").removeAttribute("aria-invalid");
    $("url-error").hidden = true;
    updateOpenLink();
  });
  $("baseline-mode").addEventListener("change", updateBaselineHint);
  $("run-form").addEventListener("submit", startRun);
  document.querySelectorAll(".navlink").forEach((link) => link.addEventListener("click", () => showView(link.dataset.view)));
  setupTabs();

  const params = new URLSearchParams(location.search);
  if (scenarios.some((s) => s.name === params.get("scenario"))) select.value = params.get("scenario");
  renderSites();
  const site = document.querySelector(`input[name="site"][value="${CSS.escape(params.get("site") || "")}"]`);
  if (site && site.value !== "custom") { site.checked = true; syncUrl(); }
  if (params.has("scenario") || params.has("site")) history.replaceState(null, "", location.pathname);
  updateBaselineHint();
  await Promise.all([loadBaselines(), loadHistory()]);

  const run = params.get("run");
  if (run) openRun(run, false).catch(() => history.replaceState(null, "", location.pathname));
  showView(location.hash.slice(1) || "tests", false);
}

function showView(view, focus = true) {
  if (!["tests", "history", "settings"].includes(view)) view = "tests";
  for (const v of ["tests", "history", "settings"]) $(`view-${v}`).hidden = v !== view;
  document.querySelectorAll(".navlink").forEach((link) => link.toggleAttribute("aria-current", link.dataset.view === view));
  document.querySelectorAll(".navlink[aria-current]").forEach((link) => link.setAttribute("aria-current", "page"));
  history.replaceState(null, "", `${location.pathname}${location.search}${view === "tests" ? "" : `#${view}`}`);
  if (view === "history") loadHistory();
  if (view === "settings") renderSettings();
  if (focus) $("main").focus();
}

function currentScenario() {
  return state.scenarios.find((s) => s.name === $("scenario").value);
}

function renderSites() {
  const scenario = currentScenario();
  $("scenario-desc").textContent = scenario ? `${scenario.description} (${scenario.steps.length} steps)` : "";
  const options = isDemo(scenario)
    ? state.config.demo.map((d) => ({ value: d.id, label: d.label, note: d.id === "v1" ? "\"Sign in\" is a real <button>" : "\"Sign in\" became a <div>", url: d.url }))
    : [{ value: "default", label: siteLabel(scenario.url), note: "Real website", url: scenario.url }];
  options.push({ value: "custom", label: "Custom URL", note: "", url: "" });
  const group = $("sites");
  group.replaceChildren(...options.map((o, index) =>
    h("label", { class: "radio" },
      h("input", { type: "radio", name: "site", value: o.value, checked: index === 0, "data-url": o.url, onchange: syncUrl }),
      h("span", {}, o.label, o.note ? h("small", {}, o.note) : null),
    )));
  syncUrl();
}

function syncUrl() {
  const checked = document.querySelector('input[name="site"]:checked');
  if (checked.value === "custom") {
    $("url").value = "";
    $("url").focus();
  } else {
    $("url").value = checked.dataset.url;
  }
  $("url").removeAttribute("aria-invalid");
  $("url-error").hidden = true;
  updateOpenLink();
}

function updateOpenLink() {
  const url = $("url").value;
  $("open-page").href = url || "#";
  $("open-page").hidden = !url;
}

function updateBaselineHint() {
  $("baseline-hint").textContent = BASELINE_HINTS[$("baseline-mode").value];
}

async function loadBaselines() {
  state.baselines = await api("/api/baselines");
  renderBaselineBox();
}

function renderBaselineBox() {
  const box = $("baseline-box");
  const baseline = state.baselines.find((b) => b.scenario === $("scenario").value);
  if (!baseline) {
    box.replaceChildren(h("p", { class: "empty" }, "No baseline for this scenario yet."));
    return;
  }
  box.replaceChildren(
    h("div", { class: "row" },
      h("span", {}, "Baseline: ", h("strong", {}, siteLabel(baseline.url)), ` · ${timeLabel(baseline.created_at)}`),
      h("button", { type: "button", class: "btn danger", onclick: () => deleteBaseline(baseline.scenario) }, "Delete"),
    ),
    h("div", {}, `Tab order: ${baseline.tab_order.join(" → ")}`),
  );
}

async function deleteBaseline(scenario) {
  await api(`/api/baselines/${encodeURIComponent(scenario)}`, { method: "DELETE" });
  await loadBaselines();
  if (!$("view-settings").hidden) renderSettings();
  else $("run-button").focus();
}

async function loadHistory() {
  const runs = await api("/api/runs");
  const box = $("history");
  if (!runs.length) {
    box.replaceChildren(h("p", { class: "empty", style: "padding: 20px" }, "No runs yet. Start one from the Tests tab."));
    return;
  }
  box.replaceChildren(h("table", {},
    h("thead", {}, h("tr", {}, ["Result", "Scenario", "Site", "Started", "Time", ""].map((t) => h("th", { scope: "col" }, t || h("span", { class: "sr-only" }, "Actions"))))),
    h("tbody", {}, runs.map((run) =>
      h("tr", { class: run.id === state.runId ? "current" : "" },
        h("td", {}, run.verdict ? status(run.verdict.toLowerCase(), run.verdict) : status("skipped", "RUNNING")),
        h("td", {}, scenarioTitle(run.scenario)),
        h("td", {}, h("span", { title: run.url }, siteLabel(run.url))),
        h("td", {}, run.started_at ? timeLabel(run.started_at) : "in progress"),
        h("td", {}, run.duration_s ? `${run.duration_s}s` : ""),
        h("td", {}, h("button", { type: "button", class: "btn", onclick: () => { showView("tests"); openRun(run.id); } },
          "Open", h("span", { class: "sr-only" }, ` ${siteLabel(run.url)} ${scenarioTitle(run.scenario)} run`))),
      ))),
  ));
}

async function startRun(event) {
  event.preventDefault();
  const url = $("url").value.trim();
  if (!/^https?:\/\/\S+$/.test(url)) {
    $("url").setAttribute("aria-invalid", "true");
    $("url-error").textContent = "Enter a full address that starts with http:// or https://";
    $("url-error").hidden = false;
    $("url").focus();
    return;
  }
  setRunning(true);
  try {
    const body = { scenario: $("scenario").value, url, baseline_mode: $("baseline-mode").value };
    const run = await api("/api/runs", { method: "POST", body: JSON.stringify(body) });
    state.runId = run.id;
    state.result = null;
    showProgress(run.url, body.scenario);
    pollRun(run.id);
  } catch (error) {
    showError("Could not start the run", error.message);
    setRunning(false);
  }
}

function setRunning(running) {
  const button = $("run-button");
  button.disabled = running;
  button.querySelector("span").textContent = running ? "Running…" : "Run Test";
  $("result").setAttribute("aria-busy", String(running));
}

function showSection(id) {
  for (const s of ["result-empty", "result-running", "result-done"]) $(s).hidden = s !== id;
}

function showProgress(url, scenario) {
  showSection("result-running");
  $("running-title").textContent = `${scenarioTitle(scenario)} — ${siteLabel(url)}`;
  $("running-url").textContent = `Testing ${url}`;
  $("log").replaceChildren();
  $("log-summary").textContent = "Live log";
  renderProgress(0);
  const started = Date.now();
  clearInterval(state.timer);
  $("running-time").textContent = "Time: 0s";
  state.timer = setInterval(() => { $("running-time").textContent = `Time: ${Math.round((Date.now() - started) / 1000)}s`; }, 1000);
}

function showError(title, message) {
  clearInterval(state.timer);
  showSection("result-running");
  $("running-title").textContent = title;
  $("running-url").textContent = message || "";
  $("log-details").open = true;
}

function renderProgress(current, finished = false) {
  $("progress").replaceChildren(...STAGES.map((stage) => {
    const done = finished || stage.module < current;
    const active = !finished && stage.module === current;
    return h("li", { class: done ? "done" : active ? "active" : "", "aria-current": active ? "step" : null },
      h("span", { class: "dot", "aria-hidden": "true" }, done ? "✓" : ""),
      h("span", {}, stage.label, h("span", { class: "sr-only" }, done ? " (done)" : active ? " (in progress)" : " (waiting)")),
    );
  }));
}

function pollRun(id) {
  clearTimeout(state.poll);
  const tick = async () => {
    try {
      const data = await api(`/api/runs/${id}`);
      renderLog(data.log);
      const modules = data.log.map((line) => (line.match(/Module (\d)/) || [])[1]).filter(Boolean).map(Number);
      renderProgress(modules.length ? Math.max(...modules) : 0, Boolean(data.result));
      if (data.result) {
        setRunning(false);
        showResult(data.result);
        await loadBaselines();
        return;
      }
      if (data.status === "error") {
        setRunning(false);
        showError("The run crashed", data.error);
        return;
      }
    } catch (error) {
      setRunning(false);
      showError("Lost contact with the server", error.message);
      return;
    }
    state.poll = setTimeout(tick, 600);
  };
  tick();
}

function renderLog(lines) {
  const log = $("log");
  if (!lines.length || lines.length === log.children.length) return;
  for (const line of lines.slice(log.children.length)) {
    const cls = /FAIL|critical|crashed|\[llm\]/.test(line) ? "fail" : /: PASS/.test(line) ? "pass" : "";
    log.append(h("li", { class: cls }, line));
  }
  log.scrollTop = log.scrollHeight;
  $("log-summary").textContent = `Live log (${lines.length} ${lines.length === 1 ? "line" : "lines"})`;
}

async function openRun(id, focus = true) {
  clearTimeout(state.poll);
  state.runId = id;
  const data = await api(`/api/runs/${id}`);
  if (!data.result) {
    setRunning(true);
    showProgress(data.url || "", data.scenario || "");
    pollRun(id);
    return;
  }
  showResult(data.result, focus);
}

function stat(label, value, tone) {
  return h("li", { class: tone || "" }, `${label}:`, h("strong", {}, value));
}

function showResult(result, focus = true) {
  clearInterval(state.timer);
  state.result = result;
  history.replaceState(null, "", `?run=${result.id}`);
  showSection("result-done");

  const pass = result.verdict === "PASS";
  const compared = result.regression && result.regression.status !== "no_baseline";
  const regressions = compared ? result.regression.regressions : [];
  const violations = result.accessibility ? result.accessibility.violations.length : 0;
  const flow = scenarioTitle(result.scenario).split(": ").pop().toLowerCase();

  $("result-title").textContent = `${scenarioTitle(result.scenario)} — ${siteLabel(result.url)}`;
  $("result-sub").textContent = pass
    ? `The ${flow} flow works with a mouse and with a keyboard`
    : regressions.length ? `Accessibility regression in the ${flow} flow` : `Accessibility problems in the ${flow} flow`;
  $("result-time").textContent = `Time: ${result.duration_s}s`;

  const primary = (result.keyboard?.issues || []).find((i) => i.severity === "critical");
  let message = result.error || (primary ? primary.message : "");
  if (!message && pass) {
    message = result.baseline_action === "saved_first" || result.baseline_action === "saved"
      ? "Both runs completed the scenario. This run was saved as the baseline: run the next version to compare with it."
      : compared ? "Both runs completed the scenario and nothing changed for the worse since the baseline." : "Both runs completed the scenario.";
  }
  $("verdict").className = `verdict ${pass ? "pass" : "fail"}`;
  $("verdict-word").textContent = result.verdict;
  $("verdict-message").textContent = message || result.summary;
  $("verdict-stats").replaceChildren(...[
    result.mouse && stat("Mouse", result.mouse.status.toUpperCase(), result.mouse.status === "pass" ? "good" : "bad"),
    result.keyboard && stat("Keyboard", result.keyboard.status.toUpperCase(), result.keyboard.status === "pass" ? "good" : "bad"),
    compared ? stat("Regressions", regressions.length, regressions.length ? "bad" : "good") : stat("Baseline", result.baseline_action === "none" ? "none" : "saved"),
    stat("axe violations", violations, violations ? "bad" : "good"),
  ].filter(Boolean));

  const changesCount = $("count-changes");
  changesCount.textContent = compared ? regressions.length : "";
  changesCount.className = `count${regressions.length ? " bad" : ""}`;
  const readerCount = $("count-reader");
  readerCount.textContent = violations || "";
  readerCount.className = `count${violations ? " bad" : ""}`;

  renderOverview(result, regressions, compared);
  renderSteps(result);
  renderChanges(result, regressions, compared);
  renderEvidence(result);
  renderReader(result.accessibility);
  selectTab("overview", false);
  $("result-title").setAttribute("tabindex", "-1");
  if (focus) $("result-title").focus();
}

function setupTabs() {
  const tabs = TABS.map((t) => $(`tab-${t}`));
  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => selectTab(TABS[index]));
    tab.addEventListener("keydown", (event) => {
      const moves = { ArrowRight: 1, ArrowLeft: -1 };
      let next = null;
      if (event.key in moves) next = (index + moves[event.key] + tabs.length) % tabs.length;
      if (event.key === "Home") next = 0;
      if (event.key === "End") next = tabs.length - 1;
      if (next === null) return;
      event.preventDefault();
      selectTab(TABS[next], true);
    });
  });
}

function selectTab(name, focus = false) {
  for (const t of TABS) {
    const tab = $(`tab-${t}`);
    const selected = t === name;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    $(`panel-${t}`).hidden = !selected;
  }
  if (focus) $(`tab-${name}`).focus();
}

function card(title, ...children) {
  return h("section", { class: "panel card" }, h("h3", { class: "card-title" }, title), ...children);
}

function changeMarks(regressions) {
  return h("ul", { class: "marks" }, regressions.map((r) =>
    h("li", {},
      h("span", { class: `mark ${r.severity === "critical" ? "bad" : "warn"}`, "aria-hidden": "true" }, r.severity === "critical" ? "✕" : "!"),
      h("span", {},
        h("span", { class: "sr-only" }, `${r.severity}: `), r.message,
        r.before || r.after ? h("span", { class: "change" }, h("span", { class: "before" }, r.before), " → ", h("span", { class: "after" }, r.after)) : null),
    )));
}

function renderOverview(result, regressions, compared) {
  const panel = $("panel-overview");
  const finding = result.finding;
  const pass = result.verdict === "PASS";
  const left = h("div", { class: "stack" });
  const right = h("div", { class: "stack" });

  if (!pass && finding) {
    left.append(card("What broke",
      h("div", { class: "problem" },
        h("p", { class: "problem-title" }, (finding.title_hint || finding.summary).replace(/^\[A11y\]\s*/, "")),
        h("dl", {}, h("dt", {}, "Expected:"), h("dd", {}, finding.expected), h("dt", {}, "Actual:"), h("dd", {}, finding.actual)),
      )));
    if (finding.steps_to_reproduce.length) {
      left.append(card("Steps to reproduce", h("ol", { class: "repro" }, finding.steps_to_reproduce.map((s) => h("li", {}, h("span", {}, s))))));
    }
    if (finding.suggested_fix) {
      const fix = h("div", { class: "fix" });
      fix.innerHTML = markdown(finding.suggested_fix);
      right.append(card("Suggested fix", fix));
    }
  } else if (!pass) {
    const issues = [...(result.keyboard?.issues || [])];
    left.append(card("What broke",
      result.error ? h("div", { class: "problem" }, h("p", { class: "problem-title" }, result.error)) : null,
      issues.length ? h("ul", { class: "marks" }, issues.map((i) => h("li", {}, h("span", { class: "mark bad", "aria-hidden": "true" }, "✕"), h("span", {}, i.message)))) : null,
    ));
  } else {
    const keyboardPresses = (result.keyboard?.steps || []).reduce((sum, s) => sum + (s.tab_presses || 0), 0);
    left.append(card("What was checked",
      h("ul", { class: "marks" },
        h("li", {}, h("span", { class: "mark good", "aria-hidden": "true" }, "✓"), h("span", {}, `Mouse run: all ${result.mouse.steps.length} steps passed`)),
        h("li", {}, h("span", { class: "mark good", "aria-hidden": "true" }, "✓"), h("span", {}, `Keyboard run: all ${result.keyboard.steps.length} steps passed with ${keyboardPresses} Tab presses`)),
        h("li", {}, h("span", { class: "mark good", "aria-hidden": "true" }, "✓"), h("span", {}, `Every element the scenario uses is reachable with Tab`)),
      )));
  }

  const others = (result.keyboard?.issues || []).filter((i) => i.severity !== "critical");
  const violations = result.accessibility?.violations || [];
  if (pass && (others.length || violations.length)) {
    left.append(card("Worth fixing",
      h("p", { class: "hint", style: "margin: 0 0 12px" }, "These do not stop the flow, so the test still passes."),
      h("ul", { class: "marks" },
        others.map((i) => h("li", {}, h("span", { class: "mark warn", "aria-hidden": "true" }, "!"), h("span", {}, i.message))),
        violations.map((v) => h("li", {}, h("span", { class: "mark warn", "aria-hidden": "true" }, "!"), h("span", {}, `${v.help} (axe-core ${v.id}, ${v.impact})`))),
      ),
      violations.length ? h("button", { type: "button", class: "more", onclick: () => selectTab("reader", true) }, "See the suggested fixes") : null,
    ));
  }

  if (compared && regressions.length) {
    right.append(card(`Changed since baseline`,
      h("p", { class: "hint", style: "margin: 0 0 12px" }, `Baseline: ${siteLabel(result.regression.baseline_url)}, ${timeLabel(result.regression.baseline_created_at)}`),
      changeMarks(regressions.slice(0, 4)),
      regressions.length > 4 ? h("button", { type: "button", class: "more", onclick: () => selectTab("changes", true) }, `See all ${regressions.length} changes`) : null,
    ));
  } else {
    const baselineText = compared
      ? `Compared with the baseline from ${siteLabel(result.regression.baseline_url)} (${timeLabel(result.regression.baseline_created_at)}). Nothing changed for the worse.`
      : result.baseline_action === "saved_first" || result.baseline_action === "saved"
        ? "This run is now the baseline. The next run of this scenario will be compared with it."
        : "There was no baseline to compare with. Run a version that passes first to save one.";
    right.append(card("Baseline", h("p", { style: "margin: 0" }, baselineText)));
  }
  if (result.llm && result.llm.errors.length) {
    right.append(h("p", { class: "notice" }, `${result.llm.errors.join(" · ")} (fell back to text matching)`));
  }
  panel.replaceChildren(h("div", { class: "grid2" }, left, right));
}

function stepList(steps) {
  return h("ol", { class: "steps" }, steps.map((step) => {
    const target = step.target ? `"${step.target}"` : `"${step.value}"`;
    const verb = { fill: "Type into", click: "Activate", check: "Check", press: "Press", expect_text: "See", expect_url: "Reach" }[step.action] || step.action;
    const details = [];
    if (step.element) details.push(`<${step.element.tag}${step.element.role ? ` role="${step.element.role}"` : ""}> "${name(step.element)}"`);
    if (step.method) details.push(finder(step.method));
    if (step.attempts > 1) details.push(`${step.attempts} attempts`);
    if (step.tab_presses) details.push(`${step.tab_presses} × Tab`);
    if (step.activation_key) details.push(step.activation_key === "type" ? "typed" : `pressed ${step.activation_key}`);
    return h("li", { class: step.status },
      status(step.status),
      h("span", {}, `${verb} ${target}`),
      details.length ? h("span", { class: "detail" }, details.join(" · ")) : null,
      step.error ? h("span", { class: "detail error-text" }, step.error) : null,
    );
  }));
}

function renderSteps(result) {
  const mouse = result.mouse;
  const keyboard = result.keyboard;
  const mouseCard = h("section", { class: "panel card" }, h("h3", { class: "card-title" }, "Mouse run", h("small", {}, "like a sighted mouse user")));
  if (mouse) {
    mouseCard.append(stepList(mouse.steps));
    if (mouse.error && !mouse.steps.some((s) => s.error)) mouseCard.append(h("p", { class: "error-text" }, mouse.error));
  } else mouseCard.append(h("p", { class: "empty" }, "No mouse run."));

  const keyCard = h("section", { class: "panel card" }, h("h3", { class: "card-title" }, "Keyboard run", h("small", {}, "Tab, Enter and Space only")));
  if (keyboard) {
    keyCard.append(stepList(keyboard.steps));
    const missed = keyboard.issues.find((i) => i.kind === "unreachable" || i.kind === "focus_trap");
    const noRing = new Set(keyboard.issues.filter((i) => i.kind === "no_focus_indicator").map((i) => i.element.ap_id));
    const path = h("ol", { class: "path", "aria-label": "Where focus went after each Tab press" });
    for (const stop of keyboard.focus_path) {
      if (missed && missed.press === stop.press) path.append(h("li", { class: "target-missed" }, `✕ ${name(missed.element)} skipped`));
      if (!stop.element) path.append(h("li", { class: "left" }, h("span", { class: "n" }, stop.press), "left the page"));
      else path.append(h("li", { class: noRing.has(stop.element.ap_id) ? "noring" : "" }, h("span", { class: "n" }, stop.press), name(stop.element)));
    }
    keyCard.append(h("h3", {}, "Where focus went"), path);
    if (missed || noRing.size) {
      keyCard.append(h("div", { class: "legend" },
        missed ? h("span", { class: "l-miss" }, "skipped by Tab") : null,
        noRing.size ? h("span", { class: "l-ring" }, "no visible focus ring") : null));
    }
    const others = keyboard.issues.filter((i) => i !== missed);
    if (others.length) {
      keyCard.append(h("h3", {}, "Other keyboard problems"), h("ul", { class: "list" }, others.map((issue) =>
        h("li", {}, h("div", { class: "row" }, status(issue.severity), h("span", {}, issue.message))))));
    }
  } else keyCard.append(h("p", { class: "empty" }, "No keyboard run."));
  $("panel-steps").replaceChildren(h("div", { class: "grid-even" }, mouseCard, keyCard));
}

function renderChanges(result, regressions, compared) {
  const panel = $("panel-changes");
  if (!compared) {
    panel.replaceChildren(card("Changes", h("p", { class: "empty" }, result.baseline_action === "none"
      ? "There was no baseline to compare with, so no changes are listed."
      : "This run became the baseline, so there is nothing to compare yet.")));
    return;
  }
  panel.replaceChildren(card(`Changed since baseline`,
    h("p", { class: "hint", style: "margin: 0 0 14px" }, `Baseline: ${result.regression.baseline_url}, saved ${timeLabel(result.regression.baseline_created_at)}`),
    regressions.length
      ? h("ul", { class: "list" }, regressions.map((r) =>
        h("li", {},
          h("div", { class: "row" }, status(r.severity), h("span", {}, r.message)),
          r.before || r.after ? h("span", { class: "change" }, h("span", { class: "before" }, r.before), " → ", h("span", { class: "after" }, r.after)) : null)))
      : h("p", { class: "ok-note" }, "Nothing changed for the worse."),
  ));
}

function renderEvidence(result) {
  const panel = $("panel-evidence");
  const ev = result.evidence;
  if (!ev) {
    panel.replaceChildren(card("Evidence", h("p", { class: "empty" }, "No evidence.")));
    return;
  }
  const figures = h("div", { class: "evidence-grid" });
  if (ev.failure_screenshot) {
    const src = artifact(ev.failure_screenshot);
    figures.append(h("figure", {},
      h("a", { href: src, target: "_blank", rel: "noopener" }, h("img", { src, alt: ev.failure_caption || "The moment focus should have reached the element" })),
      h("figcaption", {}, "The moment focus should have reached the element. Red dashed: the element. Green: where focus went.")));
  }
  if (ev.gif) {
    const src = artifact(ev.gif);
    figures.append(h("figure", {},
      h("a", { href: src, target: "_blank", rel: "noopener" }, h("img", { src, alt: "Animation of keyboard focus moving with each Tab press" })),
      h("figcaption", {}, "Every Tab press, in order")));
  }
  const body = h("section", { class: "panel card" }, h("h3", { class: "card-title" }, "Evidence"));
  if (figures.children.length) body.append(figures);
  else body.append(h("p", { class: "empty" }, "No screenshots: nothing failed."));

  const videos = Object.entries(ev.videos || {});
  if (videos.length) {
    const wrap = h("div", { class: "evidence-grid" });
    for (const [mode, path] of videos) {
      wrap.append(h("figure", {}, h("video", { src: artifact(path), controls: true, preload: "metadata", "aria-label": `Video of the ${mode} run` }), h("figcaption", {}, `${mode === "keyboard" ? "Keyboard" : "Mouse"} run`)));
    }
    body.append(h("details", { style: "margin-top: 16px" }, h("summary", {}, `Videos (${videos.length})`), wrap));
  }
  const problems = ev.console.filter((c) => ["error", "warning", "pageerror"].includes(c.type)).length;
  body.append(h("details", {},
    h("summary", {}, `Browser console (${ev.console.length}${problems ? `, ${problems} warnings or errors` : ""})`),
    ev.console.length
      ? h("table", {}, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Run"), h("th", { scope: "col" }, "Type"), h("th", { scope: "col" }, "Message"))),
        h("tbody", {}, ev.console.map((c) => h("tr", {}, h("td", {}, c.mode), h("td", {}, c.type), h("td", { class: "mono" }, c.text)))))
      : h("p", { class: "empty" }, "No console messages.")));
  const failed = ev.network.filter((n) => n.failure || (n.status && n.status >= 400)).length;
  body.append(h("details", {},
    h("summary", {}, `Network requests (${ev.network.length}${failed ? `, ${failed} failed` : ""})`),
    h("table", {}, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Run"), h("th", { scope: "col" }, "Method"), h("th", { scope: "col" }, "Status"), h("th", { scope: "col" }, "URL"))),
      h("tbody", {}, ev.network.map((n) => h("tr", {}, h("td", {}, n.mode), h("td", {}, n.method), h("td", {}, n.status ?? n.failure), h("td", { class: "mono" }, n.url)))))));
  panel.replaceChildren(body);
}

function renderReader(report) {
  const panel = $("panel-reader");
  if (!report) {
    panel.replaceChildren(card("Screen reader view", h("p", { class: "empty" }, "No analysis.")));
    return;
  }
  const body = h("section", { class: "panel card" }, h("h3", { class: "card-title" }, "Screen reader view", h("small", {}, "accessibility tree and axe-core")));
  if (report.violations.length) {
    body.append(h("p", { class: "hint", style: "margin: 0 0 12px" }, `axe-core found ${report.violations.length} rule ${report.violations.length === 1 ? "violation" : "violations"}. Fixes suggested by ${report.method === "llm" ? llmName() : "built-in templates"}.`));
    body.append(h("ul", { class: "list" }, report.violations.map((v) => {
      const fixes = report.fixes.filter((f) => f.rule_id === v.id);
      return h("li", {},
        h("div", { class: "row" }, status(v.impact), h("strong", {}, v.help), h("a", { href: v.help_url, target: "_blank", rel: "noopener" }, v.id)),
        v.nodes.slice(0, 3).map((n) => h("pre", {}, n.html)),
        v.nodes.length > 3 ? h("p", { class: "hint" }, `and ${v.nodes.length - 3} more`) : null,
        fixes.map((f) => h("div", {}, h("p", { class: "hint" }, h("strong", {}, "Fix: "), f.explanation), h("pre", {}, f.fix))));
    })));
  } else {
    body.append(h("p", { class: "ok-note" }, "axe-core found no rule violations."));
  }
  const interactive = new Set(["button", "link", "textbox", "checkbox", "radio", "combobox", "searchbox", "switch", "tab", "menuitem"]);
  const rows = report.nodes.filter((n) => n.name || interactive.has(n.role));
  body.append(h("details", { style: "margin-top: 16px" },
    h("summary", {}, `What a screen reader sees (${report.nodes.filter((n) => interactive.has(n.role)).length} interactive elements)`),
    h("table", {}, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Role"), h("th", { scope: "col" }, "Name"), h("th", { scope: "col" }, "Focusable"))),
      h("tbody", {}, rows.slice(0, 80).map((n) =>
        h("tr", {}, h("td", { class: "mono" }, n.role === "StaticText" ? "text" : n.role), h("td", {}, n.name || "(no name)"), h("td", {}, n.focusable ? "yes" : "no")))))));
  panel.replaceChildren(body);
}

function renderSettings() {
  const c = state.config;
  $("settings-llm").replaceChildren(
    h("dl", { class: "kv" },
      h("dt", {}, "Status"), h("dd", {}, c.llm_enabled ? status("pass", "ON") : status("warning", "OFF"), " ", c.llm_enabled ? "" : c.llm_status),
      h("dt", {}, "Provider"), h("dd", {}, c.llm_label.split(" · ")[0] || c.llm_provider),
      h("dt", {}, "Model"), h("dd", { class: "mono" }, c.model || "default"),
    ),
    h("p", { class: "hint", style: "margin-top: 14px" }, "To change it, edit these lines in .env and restart the server:"),
    h("pre", {}, "ACCESSPROOF_LLM_PROVIDER=gemini\nGEMINI_API_KEY=...\nACCESSPROOF_LLM_MODEL="),
    h("p", { class: "hint" }, "Providers: anthropic, gemini, groq, openrouter, ollama. Leave the model empty for the provider's default. With no model, the agent finds elements by text matching and uses built-in fix templates."),
  );
  const box = $("settings-baselines");
  if (!state.baselines.length) {
    box.replaceChildren(h("p", { class: "empty" }, "No baselines yet. The first passing run of a scenario is saved as its baseline."));
    return;
  }
  box.replaceChildren(h("ul", { class: "list" }, state.baselines.map((b) =>
    h("li", {},
      h("div", { class: "row", style: "justify-content: space-between" },
        h("strong", {}, scenarioTitle(b.scenario)),
        h("button", { type: "button", class: "btn danger", onclick: () => deleteBaseline(b.scenario) }, "Delete", h("span", { class: "sr-only" }, ` baseline for ${scenarioTitle(b.scenario)}`))),
      h("p", { class: "hint" }, `${siteLabel(b.url)} · ${timeLabel(b.created_at)} · ${b.elements} interactive elements`),
      h("p", { class: "hint" }, `Tab order: ${b.tab_order.join(" → ")}`)))));
}

function escapeHtml(text) {
  return text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function inline(text) {
  return text.replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
}

function markdown(source) {
  const lines = escapeHtml(source).split("\n");
  const out = [];
  let code = null;
  for (const line of lines) {
    if (line.startsWith("```")) {
      if (code === null) code = [];
      else { out.push(`<pre><code>${code.join("\n")}</code></pre>`); code = null; }
      continue;
    }
    if (code !== null) code.push(line);
    else if (line.trim()) out.push(`<p>${inline(line)}</p>`);
  }
  if (code !== null) out.push(`<pre><code>${code.join("\n")}</code></pre>`);
  return out.join("\n");
}

init().catch((error) => showError("Could not load AccessProof", error.message));
