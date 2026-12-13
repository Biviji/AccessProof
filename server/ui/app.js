const state = { config: null, scenarios: [], runId: null, result: null, poll: null };

const STAGES = [
  { module: 1, label: "Mouse run" },
  { module: 2, label: "Keyboard run" },
  { module: 3, label: "Screen reader view" },
  { module: 4, label: "Baseline comparison" },
  { module: 5, label: "Evidence" },
];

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

function versionOf(url) {
  const match = (url || "").match(/\/demo\/(v\d)\//);
  return match ? match[1] : "";
}

function siteLabel(url) {
  const version = versionOf(url);
  if (version) return `Version ${version.slice(1)}`;
  try { return new URL(url).host; } catch { return url || "the site"; }
}

function timeLabel(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  const today = new Date().toDateString() === date.toDateString();
  return today ? date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : date.toLocaleString([], { dateStyle: "short", timeStyle: "short" });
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

async function init() {
  const [config, scenarios] = await Promise.all([api("/api/config"), api("/api/scenarios")]);
  state.config = config;
  state.scenarios = scenarios;
  const llm = $("pill-llm");
  llm.textContent = config.llm_enabled ? `LLM: ${config.llm_label}` : "LLM off: using text matching";
  llm.title = config.llm_enabled ? "" : config.llm_status;
  llm.className = `pill ${config.llm_enabled ? "on" : "off"}`;

  const select = $("scenario");
  for (const s of scenarios) select.append(h("option", { value: s.name }, s.name));
  select.addEventListener("change", () => { updateScenario(); loadBaselines(); });

  const versions = $("versions");
  config.demo.forEach((demo, index) => {
    versions.append(h("label", { class: "choice" },
      h("input", { type: "radio", name: "target", value: demo.id, checked: index === 0 }),
      h("span", {}, demo.label, h("small", {}, demo.id === "v1" ? "\"Sign in\" is a real <button>" : "\"Sign in\" became a <div>")),
    ));
  });
  document.querySelectorAll('input[name="target"]').forEach((radio) => radio.addEventListener("change", syncUrl));
  $("url").addEventListener("input", () => {
    document.querySelector('input[name="target"][value="custom"]').checked = true;
    updateOpenLink();
  });
  $("baseline-mode").addEventListener("change", updateBaselineHint);
  updateBaselineHint();
  $("run-form").addEventListener("submit", startRun);
  $("baseline-delete").addEventListener("click", deleteBaseline);
  updateScenario();
  syncUrl();
  await Promise.all([loadBaselines(), loadHistory()]);
  const run = new URLSearchParams(location.search).get("run");
  if (run) openRun(run).catch(() => history.replaceState(null, "", "/"));
}

const BASELINE_HINTS = {
  auto: "Compares with the saved baseline. If there is none, the first passing run becomes the baseline.",
  save: "Replaces the baseline with this run, whatever the result.",
  compare: "Compares with the saved baseline and never changes it.",
};

function updateBaselineHint() {
  $("baseline-hint").textContent = BASELINE_HINTS[$("baseline-mode").value];
}

function updateScenario() {
  const scenario = state.scenarios.find((s) => s.name === $("scenario").value);
  $("scenario-desc").textContent = scenario ? `${scenario.description} (${scenario.steps.length} steps)` : "";
}

function syncUrl() {
  const choice = document.querySelector('input[name="target"]:checked').value;
  const demo = state.config.demo.find((d) => d.id === choice);
  if (demo) $("url").value = demo.url;
  else $("url").focus();
  updateOpenLink();
}

function updateOpenLink() {
  $("open-page").href = $("url").value || "#";
}

async function loadBaselines() {
  const baselines = await api("/api/baselines");
  const baseline = baselines.find((b) => b.scenario === $("scenario").value);
  const info = $("baseline-info");
  info.replaceChildren();
  $("baseline-delete").hidden = !baseline;
  if (!baseline) {
    info.append("None yet. The first run that passes is saved as the baseline.");
    return;
  }
  info.append(h("div", { class: "baseline-meta" },
    h("div", {}, h("strong", {}, siteLabel(baseline.url)), ` · saved ${timeLabel(baseline.created_at)}`),
    h("div", {}, `${baseline.elements} interactive elements`),
    h("div", {}, `Tab order: ${baseline.tab_order.join(" → ")}`),
  ));
}

async function deleteBaseline() {
  await api(`/api/baselines/${encodeURIComponent($("scenario").value)}`, { method: "DELETE" });
  await loadBaselines();
  $("run-button").focus();
}

async function loadHistory() {
  const runs = await api("/api/runs");
  const list = $("history");
  list.replaceChildren();
  if (!runs.length) {
    list.append(h("li", { class: "hint" }, "No runs yet."));
    return;
  }
  for (const run of runs.slice(0, 10)) {
    const verdict = run.verdict ? run.verdict.toLowerCase() : "skipped";
    list.append(h("li", {},
      h("button", { type: "button", title: run.summary || run.url, "aria-current": run.id === state.runId ? "true" : null, onclick: () => openRun(run.id) },
        run.verdict ? status(verdict, run.verdict) : status("skipped", "RUNNING"),
        h("span", { class: "what" }, `${siteLabel(run.url)} · ${run.scenario}`),
        h("span", { class: "meta" }, run.started_at ? timeLabel(run.started_at) : "in progress"),
      ),
    ));
  }
}

async function startRun(event) {
  event.preventDefault();
  setRunning(true);
  try {
    const body = { scenario: $("scenario").value, url: $("url").value || null, baseline_mode: $("baseline-mode").value };
    const run = await api("/api/runs", { method: "POST", body: JSON.stringify(body) });
    state.runId = run.id;
    state.result = null;
    showProgress(run.url);
    await loadHistory();
    pollRun(run.id);
  } catch (error) {
    setVerdict("fail", "ERROR", "Could not start the run", error.message);
    setRunning(false);
  }
}

function setRunning(running) {
  const button = $("run-button");
  button.disabled = running;
  button.textContent = running ? "Running…" : "Run Agent";
}

function showProgress(url) {
  setVerdict("running", "RUNNING", `Testing ${siteLabel(url)}`, url);
  $("report").hidden = true;
  $("progress-card").hidden = false;
  $("log-details").open = false;
  $("log").replaceChildren();
  $("log-details").querySelector("summary").textContent = "Run log";
  renderProgress(0);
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
        await Promise.all([loadHistory(), loadBaselines()]);
        return;
      }
      if (data.status === "error") {
        setRunning(false);
        setVerdict("fail", "ERROR", "The run crashed", data.error);
        $("log-details").open = true;
        return;
      }
    } catch (error) {
      setVerdict("fail", "ERROR", "Lost contact with the server", error.message);
      setRunning(false);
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
  $("log-details").querySelector("summary").textContent = `Run log (${lines.length} ${lines.length === 1 ? "line" : "lines"})`;
}

async function openRun(id) {
  clearTimeout(state.poll);
  state.runId = id;
  const data = await api(`/api/runs/${id}`);
  if (!data.result) {
    showProgress("");
    pollRun(id);
    return;
  }
  $("log").replaceChildren();
  showResult(data.result);
  await loadHistory();
}

function setVerdict(kind, badge, title, summary, stats = []) {
  $("verdict").className = `verdict ${kind}`;
  $("verdict-badge").textContent = badge;
  $("verdict-title").textContent = title;
  $("verdict-summary").textContent = summary;
  $("verdict-stats").replaceChildren(...stats);
}

function stat(label, value, tone) {
  return h("li", { class: tone || "" }, `${label}: `, h("strong", {}, value));
}

function showResult(result) {
  state.result = result;
  history.replaceState(null, "", `?run=${result.id}`);
  const pass = result.verdict === "PASS";
  const compared = result.regression && result.regression.status !== "no_baseline";
  const regressions = compared ? result.regression.regressions.length : null;
  const site = siteLabel(result.url);
  let title;
  if (pass) title = `${site}: the ${result.scenario} flow works with a mouse and with a keyboard`;
  else if (compared && regressions) title = `${site}: accessibility regression in the ${result.scenario} flow`;
  else title = `${site}: accessibility problems in the ${result.scenario} flow`;
  const primary = (result.keyboard?.issues || []).find((i) => i.severity === "critical");
  let summary = result.error || (primary ? primary.message : "");
  if (!summary && pass) summary = result.baseline_action === "saved_first" ? "Saved as the baseline. Run another version to compare with it." : "Matches the baseline.";
  if (!summary) summary = result.summary;
  const violations = result.accessibility ? result.accessibility.violations.length : 0;
  const stats = [
    result.mouse && stat("Mouse", result.mouse.status.toUpperCase(), result.mouse.status === "pass" ? "good" : "bad"),
    result.keyboard && stat("Keyboard", result.keyboard.status.toUpperCase(), result.keyboard.status === "pass" ? "good" : "bad"),
    compared ? stat("Regressions", regressions, regressions ? "bad" : "good") : stat("Baseline", result.baseline_action === "none" ? "none" : "saved"),
    stat("axe violations", violations, violations ? "bad" : "good"),
    stat("Time", `${result.duration_s}s`),
  ].filter(Boolean);
  setVerdict(pass ? "pass" : "fail", result.verdict, title, summary, stats);
  $("progress-card").hidden = $("log").children.length === 0;
  renderProgress(5, true);
  $("report").hidden = false;
  renderBroke(result);
  renderEvidence(result);
  renderMouse(result.mouse);
  renderKeyboard(result.keyboard);
  renderA11y(result.accessibility);
  $("results").focus();
}

function renderBroke(result) {
  const card = $("broke-card");
  const box = $("broke");
  box.replaceChildren();
  const finding = result.finding;
  const regressions = result.regression && result.regression.status !== "no_baseline" ? result.regression.regressions : [];
  card.hidden = result.verdict === "PASS" && !regressions.length;
  if (card.hidden) return;
  if (finding) {
    box.append(h("div", { class: "problem" },
      h("p", { class: "problem-title" }, (finding.title_hint || finding.summary).replace(/^\[A11y\]\s*/, "")),
      h("p", {}, h("span", { class: "label" }, "Expected: "), finding.expected),
      h("p", {}, h("span", { class: "label" }, "Actual: "), finding.actual),
    ));
    const grid = h("div", { class: "broke-grid" });
    if (finding.steps_to_reproduce.length) {
      grid.append(h("div", {}, h("h3", {}, "Steps to reproduce"), h("ol", { class: "repro" }, finding.steps_to_reproduce.map((s) => h("li", {}, s)))));
    }
    if (finding.suggested_fix) {
      const fix = h("div", { class: "fix" });
      fix.innerHTML = markdown(finding.suggested_fix);
      grid.append(h("div", {}, h("h3", {}, "Suggested fix"), fix));
    }
    box.append(grid);
  }
  if (regressions.length) {
    box.append(h("h3", {}, `Changed since the baseline (${siteLabel(result.regression.baseline_url)}, ${timeLabel(result.regression.baseline_created_at)})`));
    box.append(h("ul", { class: "list" }, regressions.map((r) =>
      h("li", {},
        h("div", { class: "row" }, status(r.severity), h("span", {}, r.message)),
        r.before || r.after ? h("div", { class: "change" }, h("span", { class: "before" }, r.before), " → ", h("span", { class: "after" }, r.after)) : null,
      ),
    )));
  } else if (result.regression && result.regression.status === "no_baseline") {
    box.append(h("p", { class: "notice" }, "There was no baseline to compare with, so these problems are not marked as regressions. Run a version that passes first to save one."));
  }
  if (result.llm && result.llm.errors.length) {
    box.append(h("p", { class: "notice" }, `${result.llm.errors.join(" · ")} (fell back to text matching)`));
  }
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

function renderMouse(run) {
  const box = $("mouse");
  box.replaceChildren();
  if (!run) return box.append(h("p", { class: "empty" }, "No mouse run."));
  box.append(stepList(run.steps));
  if (run.error && !run.steps.some((s) => s.error)) box.append(h("p", { class: "error-text" }, run.error));
}

function renderKeyboard(run) {
  const box = $("keyboard");
  box.replaceChildren();
  if (!run) return box.append(h("p", { class: "empty" }, "No keyboard run."));
  box.append(stepList(run.steps));
  const missed = run.issues.find((i) => i.kind === "unreachable" || i.kind === "focus_trap");
  const noRing = new Set(run.issues.filter((i) => i.kind === "no_focus_indicator").map((i) => i.element.ap_id));
  const path = h("ol", { class: "path", "aria-label": "Where focus went after each Tab press" });
  for (const stop of run.focus_path) {
    if (missed && missed.press === stop.press) {
      path.append(h("li", { class: "target-missed" }, `✕ ${name(missed.element)} skipped`));
    }
    if (!stop.element) path.append(h("li", { class: "left" }, h("span", { class: "n" }, stop.press), "left the page"));
    else path.append(h("li", { class: noRing.has(stop.element.ap_id) ? "noring" : "" }, h("span", { class: "n" }, stop.press), name(stop.element)));
  }
  box.append(h("h3", {}, "Where focus went"), path);
  if (missed || noRing.size) {
    box.append(h("div", { class: "legend" },
      missed ? h("span", { class: "l-miss" }, "skipped by Tab") : null,
      noRing.size ? h("span", { class: "l-ring" }, "no visible focus ring") : null,
    ));
  }
  const others = run.issues.filter((i) => i !== missed);
  if (others.length) {
    box.append(h("h3", {}, "Other keyboard problems"), h("ul", { class: "list" }, others.map((issue) =>
      h("li", {}, h("div", { class: "row" }, status(issue.severity), h("span", {}, issue.message))),
    )));
  } else if (!missed) {
    box.append(h("p", { class: "ok-note" }, "No keyboard problems found."));
  }
}

function renderEvidence(result) {
  const box = $("evidence");
  box.replaceChildren();
  const ev = result.evidence;
  if (!ev) return box.append(h("p", { class: "empty" }, "No evidence."));
  const grid = h("div", { class: "evidence" });
  if (ev.failure_screenshot) {
    const src = artifact(ev.failure_screenshot);
    grid.append(h("figure", {},
      h("a", { href: src, target: "_blank", rel: "noopener" }, h("img", { src, alt: ev.failure_caption || "The moment focus should have reached the element" })),
      h("figcaption", {}, "The moment focus should have reached the element. Red dashed: the element, green: where focus went"),
    ));
  }
  if (ev.gif) {
    const src = artifact(ev.gif);
    grid.append(h("figure", {},
      h("a", { href: src, target: "_blank", rel: "noopener" }, h("img", { src, alt: "Animation of keyboard focus moving with each Tab press" })),
      h("figcaption", {}, "Every Tab press, in order"),
    ));
  }
  if (!grid.children.length) grid.append(h("p", { class: "empty" }, "No screenshots: nothing failed."));
  box.append(grid);
  const videos = Object.entries(ev.videos || {});
  if (videos.length) {
    const wrap = h("div", { class: "evidence" });
    for (const [mode, path] of videos) {
      wrap.append(h("figure", {}, h("video", { src: artifact(path), controls: true, preload: "metadata", "aria-label": `Video of the ${mode} run` }), h("figcaption", {}, `${mode === "keyboard" ? "Keyboard" : "Mouse"} run`)));
    }
    box.append(h("details", {}, h("summary", {}, `Videos (${videos.length})`), wrap));
  }
  const problems = ev.console.filter((c) => ["error", "warning", "pageerror"].includes(c.type)).length;
  box.append(h("details", {},
    h("summary", {}, `Browser console (${ev.console.length}${problems ? `, ${problems} warnings or errors` : ""})`),
    ev.console.length
      ? h("table", {}, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Run"), h("th", { scope: "col" }, "Type"), h("th", { scope: "col" }, "Message"))),
        h("tbody", {}, ev.console.map((c) => h("tr", {}, h("td", {}, c.mode), h("td", {}, c.type), h("td", { class: "mono" }, c.text)))))
      : h("p", { class: "empty" }, "No console messages."),
  ));
  const failed = ev.network.filter((n) => n.failure || (n.status && n.status >= 400)).length;
  box.append(h("details", {},
    h("summary", {}, `Network requests (${ev.network.length}${failed ? `, ${failed} failed` : ""})`),
    h("table", {}, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Run"), h("th", { scope: "col" }, "Method"), h("th", { scope: "col" }, "Status"), h("th", { scope: "col" }, "URL"))),
      h("tbody", {}, ev.network.map((n) => h("tr", {}, h("td", {}, n.mode), h("td", {}, n.method), h("td", {}, n.status ?? n.failure), h("td", { class: "mono" }, n.url))))),
  ));
}

function renderA11y(report) {
  const box = $("a11y");
  box.replaceChildren();
  if (!report) return box.append(h("p", { class: "empty" }, "No analysis."));
  if (report.violations.length) {
    box.append(h("p", { class: "hint" }, `axe-core found ${report.violations.length} rule violation(s). Fixes suggested by ${report.method === "llm" ? llmName() : "built-in templates"}.`));
    box.append(h("ul", { class: "list" }, report.violations.map((v) => {
      const fixes = report.fixes.filter((f) => f.rule_id === v.id);
      return h("li", {},
        h("div", { class: "row" }, status(v.impact), h("strong", {}, v.help), h("a", { href: v.help_url, target: "_blank", rel: "noopener" }, v.id)),
        v.nodes.map((n) => h("pre", {}, n.html)),
        fixes.map((f) => h("div", {}, h("p", { class: "detail" }, f.explanation), h("pre", {}, f.fix))),
      );
    })));
  } else {
    box.append(h("p", { class: "ok-note" }, "axe-core found no rule violations."));
  }
  const interactive = new Set(["button", "link", "textbox", "checkbox", "radio", "combobox", "searchbox", "switch", "tab", "menuitem"]);
  const rows = report.nodes.filter((n) => n.name || interactive.has(n.role));
  box.append(h("details", {},
    h("summary", {}, `What a screen reader sees (${report.nodes.filter((n) => interactive.has(n.role)).length} interactive elements)`),
    h("table", {}, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Role"), h("th", { scope: "col" }, "Name"), h("th", { scope: "col" }, "Focusable"))),
      h("tbody", {}, rows.slice(0, 80).map((n) =>
        h("tr", {}, h("td", { class: "mono" }, n.role === "StaticText" ? "text" : n.role), h("td", {}, n.name || "(no name)"), h("td", {}, n.focusable ? "yes" : "no"))))),
  ));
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

init().catch((error) => setVerdict("fail", "ERROR", "Could not load AccessProof", error.message));
