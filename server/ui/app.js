const state = { config: null, scenarios: [], runId: null, result: null, poll: null };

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

async function init() {
  const [config, scenarios] = await Promise.all([api("/api/config"), api("/api/scenarios")]);
  state.config = config;
  state.scenarios = scenarios;
  const llm = $("pill-llm");
  llm.textContent = config.llm_enabled ? `Claude: on (${config.model})` : "Claude: off, using heuristics";
  llm.className = `pill ${config.llm_enabled ? "on" : "off"}`;
  const gh = $("pill-github");
  gh.textContent = config.github_configured ? `GitHub: ${config.github_repo}` : "GitHub: preview only";
  gh.className = `pill ${config.github_configured ? "on" : "off"}`;

  const select = $("scenario");
  for (const s of scenarios) select.append(h("option", { value: s.name }, s.name));
  select.addEventListener("change", updateScenario);

  const versions = $("versions");
  config.demo.forEach((demo, index) => {
    versions.append(h("label", { class: "choice" },
      h("input", { type: "radio", name: "target", value: demo.id, checked: index === 0 }),
      h("span", {}, demo.label, h("small", {}, demo.id === "v1" ? "real <button> element" : "\"Sign in\" is now a <div>")),
    ));
  });
  document.querySelectorAll('input[name="target"]').forEach((radio) => radio.addEventListener("change", syncUrl));
  $("url").addEventListener("input", () => {
    document.querySelector('input[name="target"][value="custom"]').checked = true;
    updateOpenLink();
  });
  $("run-form").addEventListener("submit", startRun);
  $("baseline-delete").addEventListener("click", deleteBaseline);
  updateScenario();
  syncUrl();
  await Promise.all([loadBaselines(), loadHistory()]);
  const latest = new URLSearchParams(location.search).get("run");
  if (latest) openRun(latest);
}

function updateScenario() {
  const scenario = state.scenarios.find((s) => s.name === $("scenario").value);
  $("scenario-desc").textContent = scenario ? `${scenario.description} · ${scenario.steps.length} steps` : "";
}

function syncUrl() {
  const choice = document.querySelector('input[name="target"]:checked').value;
  const demo = state.config.demo.find((d) => d.id === choice);
  if (demo) $("url").value = demo.url;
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
  if (!baseline) {
    info.append("No baseline yet. The first passing run is saved as the baseline.");
    $("baseline-delete").hidden = true;
    return;
  }
  info.append(
    h("div", {}, "Saved ", h("strong", {}, new Date(baseline.created_at).toLocaleString())),
    h("div", { class: "mono" }, baseline.url),
    h("div", {}, `${baseline.elements} interactive elements · Tab order: ${baseline.tab_order.join(" → ")}`),
  );
  $("baseline-delete").hidden = false;
}

async function deleteBaseline() {
  await api(`/api/baselines/${encodeURIComponent($("scenario").value)}`, { method: "DELETE" });
  await loadBaselines();
}

async function loadHistory() {
  const runs = await api("/api/runs");
  const list = $("history");
  list.replaceChildren();
  if (!runs.length) {
    list.append(h("li", { class: "hint" }, "No runs yet."));
    return;
  }
  for (const run of runs.slice(0, 12)) {
    const verdict = run.verdict ? run.verdict.toLowerCase() : "skipped";
    const version = (run.url.match(/\/demo\/(v\d)\//) || [])[1];
    list.append(h("li", {},
      h("button", { type: "button", "aria-current": run.id === state.runId ? "true" : null, onclick: () => openRun(run.id) },
        run.verdict ? status(verdict, run.verdict) : status("skipped", run.status.toUpperCase()),
        h("span", {}, `${run.scenario}${version ? " · " + version : ""}`),
        h("span", { class: "meta" }, run.id),
      ),
    ));
  }
}

async function startRun(event) {
  event.preventDefault();
  const button = $("run-button");
  button.disabled = true;
  button.textContent = "Running…";
  try {
    const body = {
      scenario: $("scenario").value,
      url: $("url").value || null,
      baseline_mode: document.querySelector('input[name="baseline"]:checked').value,
    };
    const run = await api("/api/runs", { method: "POST", body: JSON.stringify(body) });
    state.runId = run.id;
    state.result = null;
    setVerdict("running", "RUNNING", "The agent is working", run.url);
    $("report").hidden = true;
    $("log-card").hidden = false;
    $("log").replaceChildren();
    await loadHistory();
    pollRun(run.id);
  } catch (error) {
    setVerdict("fail", "ERROR", "Could not start the run", error.message);
    resetButton();
  }
}

function resetButton() {
  $("run-button").disabled = false;
  $("run-button").textContent = "Run Agent";
}

function pollRun(id) {
  clearTimeout(state.poll);
  const tick = async () => {
    try {
      const data = await api(`/api/runs/${id}`);
      renderLog(data.log);
      if (data.result) {
        resetButton();
        showResult(data.result);
        await Promise.all([loadHistory(), loadBaselines()]);
        return;
      }
      if (data.status === "error") {
        resetButton();
        setVerdict("fail", "ERROR", "The run crashed", data.error);
        return;
      }
    } catch (error) {
      setVerdict("fail", "ERROR", "Lost contact with the server", error.message);
      resetButton();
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
    const cls = /FAIL|critical|crashed/.test(line) ? "fail" : /PASS|Verdict: PASS/.test(line) ? "pass" : "";
    log.append(h("li", { class: cls }, line));
  }
  log.scrollTop = log.scrollHeight;
}

async function openRun(id) {
  clearTimeout(state.poll);
  state.runId = id;
  const data = await api(`/api/runs/${id}`);
  if (!data.result) {
    $("log-card").hidden = false;
    $("log").replaceChildren();
    setVerdict("running", "RUNNING", "The agent is working", "");
    pollRun(id);
    return;
  }
  $("log-card").hidden = true;
  showResult(data.result);
  await loadHistory();
}

function setVerdict(kind, badge, title, summary) {
  $("verdict").className = `verdict ${kind}`;
  $("verdict-badge").textContent = badge;
  $("verdict-title").textContent = title;
  $("verdict-summary").textContent = summary;
}

function showResult(result) {
  state.result = result;
  history.replaceState(null, "", `?run=${result.id}`);
  const pass = result.verdict === "PASS";
  const kb = result.keyboard;
  const version = (result.url.match(/\/demo\/(v\d)\//) || [])[1];
  const title = pass
    ? `PASS: the ${result.scenario} flow works with the mouse and the keyboard`
    : `FAIL: accessibility regression in the ${result.scenario} flow`;
  setVerdict(pass ? "pass" : "fail", result.verdict, title + (version ? ` (${version})` : ""), `${result.summary} · ${result.duration_s}s`);
  $("report").hidden = false;
  renderMouse(result.mouse);
  renderKeyboard(kb);
  renderEvidence(result);
  renderRegression(result);
  renderA11y(result.accessibility);
  renderIssue(result);
  $("results").focus();
}

function stepList(steps) {
  return h("ol", { class: "steps" }, steps.map((step) => {
    const target = step.target ? `"${step.target}"` : `"${step.value}"`;
    const verb = { fill: "Type into", click: "Activate", check: "Check", press: "Press", expect_text: "See", expect_url: "Reach" }[step.action] || step.action;
    const details = [];
    if (step.element) details.push(`${step.element.tag}${step.element.role ? `[role=${step.element.role}]` : ""} "${step.element.aria_label || step.element.label || step.element.text || step.element.placeholder || step.element.id}"`);
    if (step.method) details.push(`found by ${step.method}`);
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

function name(el) {
  return el ? el.aria_label || el.label || el.text || el.placeholder || el.name || el.id || `unnamed ${el.tag}` : "";
}

function renderKeyboard(run) {
  const box = $("keyboard");
  box.replaceChildren();
  if (!run) return box.append(h("p", { class: "empty" }, "No keyboard run."));
  box.append(stepList(run.steps));
  const missed = run.issues.find((i) => i.kind === "unreachable" || i.kind === "focus_trap");
  const noRing = new Set(run.issues.filter((i) => i.kind === "no_focus_indicator").map((i) => i.element.ap_id));
  const path = h("ol", { class: "path", "aria-label": "Focus path" });
  path.append(h("li", { class: "left" }, "start"));
  for (const stop of run.focus_path) {
    if (missed && missed.press === stop.press) {
      path.append(h("li", { class: "target-missed", title: "Focus should have landed here" }, `✕ ${name(missed.element)} skipped`));
    }
    if (!stop.element) path.append(h("li", { class: "left" }, `Tab ${stop.press}: left page`));
    else path.append(h("li", { class: noRing.has(stop.element.ap_id) ? "noring" : "" }, `Tab ${stop.press}: ${name(stop.element)}`));
  }
  box.append(h("h3", { class: "hint" }, "Where focus went"), path);
  if (run.issues.length) {
    box.append(h("ul", { class: "issues" }, run.issues.map((issue) =>
      h("li", {}, status(issue.severity), h("span", {}, issue.kind.replaceAll("_", " ")), h("span", { class: "detail" }, issue.message)),
    )));
  } else {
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
    grid.append(h("figure", {},
      h("img", { src: artifact(ev.failure_screenshot), alt: ev.failure_caption || "Screenshot at the moment focus should have reached the element" }),
      h("figcaption", {}, ev.failure_caption || "Failure moment"),
    ));
  }
  if (ev.gif) {
    grid.append(h("figure", {},
      h("img", { src: artifact(ev.gif), alt: "Animation of keyboard focus moving with each Tab press" }),
      h("figcaption", {}, "Every Tab press: green is where focus is, red dashed is the target"),
    ));
  }
  if (!grid.children.length) grid.append(h("p", { class: "empty" }, "No screenshots: nothing failed."));
  box.append(grid);
  const videos = Object.entries(ev.videos || {});
  if (videos.length) {
    const wrap = h("div", { class: "evidence" });
    for (const [mode, path] of videos) {
      wrap.append(h("figure", {}, h("video", { src: artifact(path), controls: true, preload: "metadata", "aria-label": `${mode} run video` }), h("figcaption", {}, `Video: ${mode} run`)));
    }
    box.append(h("details", {}, h("summary", {}, `Videos (${videos.length})`), wrap));
  }
  box.append(h("details", {},
    h("summary", {}, `Console (${ev.console.length})`),
    ev.console.length
      ? h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Run"), h("th", {}, "Type"), h("th", {}, "Message"))),
        h("tbody", {}, ev.console.map((c) => h("tr", {}, h("td", {}, c.mode), h("td", {}, c.type), h("td", { class: "mono" }, c.text)))))
      : h("p", { class: "empty" }, "No console messages."),
  ));
  box.append(h("details", {},
    h("summary", {}, `Network (${ev.network.length})`),
    h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Run"), h("th", {}, "Method"), h("th", {}, "Status"), h("th", {}, "URL"))),
      h("tbody", {}, ev.network.map((n) => h("tr", {}, h("td", {}, n.mode), h("td", {}, n.method), h("td", {}, n.status ?? n.failure), h("td", { class: "mono" }, n.url))))),
  ));
  const tabFrames = ev.frames.filter((f) => f.mode === "keyboard");
  if (tabFrames.length) {
    box.append(h("details", {}, h("summary", {}, `Raw keyboard screenshots (${tabFrames.length})`),
      h("ul", {}, tabFrames.map((f) => h("li", {}, h("a", { href: artifact(f.path), target: "_blank", rel: "noopener" }, f.meta.caption || f.label))))));
  }
}

function renderRegression(result) {
  const box = $("regression");
  box.replaceChildren();
  if (result.baseline_action === "saved" || result.baseline_action === "saved_first") {
    box.append(h("p", { class: "ok-note" }, result.baseline_action === "saved_first"
      ? "No baseline existed: this passing run is now the baseline. Run version 2 to compare."
      : "This run was saved as the new baseline."));
    return;
  }
  const report = result.regression;
  if (!report || report.status === "no_baseline") {
    box.append(h("p", { class: "empty" }, "No baseline to compare with. Run a version that passes first, or choose \"Save this run as the baseline\"."));
    return;
  }
  box.append(h("p", { class: "hint" }, `Compared with the baseline from ${new Date(report.baseline_created_at).toLocaleString()} (${report.baseline_url})`));
  if (!report.regressions.length) {
    box.append(h("p", { class: "ok-note" }, "No regressions: accessibility matches the baseline."));
    return;
  }
  box.append(h("ul", { class: "regressions" }, report.regressions.map((r) =>
    h("li", {},
      h("div", { class: "row" }, status(r.severity), h("strong", {}, r.kind.replaceAll("_", " "))),
      h("div", {}, r.message),
      r.before || r.after ? h("div", { class: "change" }, h("span", { class: "before" }, r.before), " → ", h("span", { class: "after" }, r.after)) : null,
    ),
  )));
}

function renderA11y(report) {
  const box = $("a11y");
  box.replaceChildren();
  if (!report) return box.append(h("p", { class: "empty" }, "No analysis."));
  const counts = report.violations.reduce((acc, v) => ({ ...acc, [v.impact]: (acc[v.impact] || 0) + 1 }), {});
  box.append(h("p", { class: "hint" }, `${report.violations.length} axe-core violation(s) · fixes by ${report.method === "llm" ? "Claude" : "templates"} · ${Object.entries(counts).map(([k, v]) => `${v} ${k}`).join(", ")}`));
  if (report.violations.length) {
    box.append(h("ul", { class: "violations" }, report.violations.map((v) => {
      const fixes = report.fixes.filter((f) => f.rule_id === v.id);
      return h("li", {},
        h("div", { class: "row" }, status(v.impact), " ", h("strong", {}, v.id), " ", h("a", { href: v.help_url, target: "_blank", rel: "noopener" }, v.help)),
        v.nodes.map((n) => h("pre", {}, n.html)),
        fixes.map((f) => h("div", {}, h("p", { class: "hint" }, f.explanation), h("pre", {}, f.fix))),
      );
    })));
  } else {
    box.append(h("p", { class: "ok-note" }, "axe-core found no violations."));
  }
  const interactive = report.nodes.filter((n) => ["button", "link", "textbox", "checkbox", "radio", "combobox", "searchbox", "switch", "tab", "menuitem"].includes(n.role));
  box.append(h("details", {},
    h("summary", {}, `Accessibility tree: ${interactive.length} interactive of ${report.nodes.length} nodes`),
    h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Role"), h("th", {}, "Name"), h("th", {}, "Focusable"))),
      h("tbody", {}, report.nodes.filter((n) => n.role !== "StaticText" || n.name).slice(0, 80).map((n) =>
        h("tr", {}, h("td", { class: "mono" }, n.role), h("td", {}, n.name || "—"), h("td", {}, n.focusable ? "yes" : "no"))))),
  ));
}

function renderIssue(result) {
  const box = $("issue");
  box.replaceChildren();
  if (result.verdict === "PASS") {
    box.append(h("p", { class: "ok-note" }, "Nothing to report: the run passed."));
    return;
  }
  const configured = state.config.github_configured;
  const actions = h("div", { class: "issue-actions" },
    h("button", { type: "button", class: "secondary", onclick: () => issue(true) }, "Preview issue"),
    h("button", { type: "button", class: "secondary", disabled: !configured, onclick: () => issue(false) }, configured ? `Create issue in ${state.config.github_repo}` : "Create GitHub issue"),
  );
  box.append(actions);
  if (!configured) box.append(h("p", { class: "notice" }, "To create real issues, set GITHUB_TOKEN and GITHUB_REPO in .env and restart the server."));
  box.append(h("div", { id: "issue-output", "aria-live": "polite" }));
  if (result.issue) showIssue(result.issue);
}

async function issue(dryRun) {
  const output = $("issue-output");
  output.replaceChildren(h("p", { class: "hint" }, dryRun ? "Writing the issue…" : "Uploading evidence and creating the issue…"));
  document.querySelectorAll("#issue button").forEach((b) => (b.disabled = true));
  try {
    const result = await api(`/api/runs/${state.result.id}/issue`, { method: "POST", body: JSON.stringify({ dry_run: dryRun }) });
    showIssue(result);
  } catch (error) {
    output.replaceChildren(h("p", { class: "error-text" }, error.message));
  } finally {
    document.querySelectorAll("#issue button").forEach((b, i) => (b.disabled = i === 1 && !state.config.github_configured));
  }
}

function showIssue(result) {
  const output = $("issue-output");
  output.replaceChildren();
  if (result.created) {
    output.append(h("p", { class: "success" }, "Issue created: ", h("a", { href: result.url, target: "_blank", rel: "noopener" }, result.url)));
  } else if (result.error) {
    output.append(h("p", { class: "error-text" }, result.error));
  } else {
    output.append(h("p", { class: "hint" }, `Preview, written by ${result.draft.method === "llm" ? "Claude" : "the template"}. Nothing was sent to GitHub.`));
  }
  const body = h("div", { class: "md" });
  body.innerHTML = markdown(result.draft.body);
  output.append(h("article", { class: "issue-preview", "aria-label": "Issue preview" },
    h("header", {}, h("h3", {}, result.draft.title), h("div", { class: "labels" }, result.draft.labels.map((l) => h("span", { class: `label ${l}` }, l)))),
    body,
  ));
}

function escapeHtml(text) {
  return text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function inline(text) {
  return text
    .replace(/!\[([^\]]*)\]\((https?:\/\/[^\s)]+)\)/g, '<img alt="$1" src="$2">')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
}

function markdown(source) {
  const lines = escapeHtml(source).split("\n");
  const out = [];
  let list = null;
  let code = null;
  const closeList = () => { if (list) { out.push(`</${list}>`); list = null; } };
  for (const line of lines) {
    if (line.startsWith("```")) {
      if (code === null) { closeList(); code = []; } else { out.push(`<pre>${code.join("\n")}</pre>`); code = null; }
      continue;
    }
    if (code !== null) { code.push(line); continue; }
    const heading = line.match(/^(#{1,3})\s+(.*)$/);
    const ordered = line.match(/^\d+\.\s+(.*)$/);
    const bullet = line.match(/^[-*]\s+(.*)$/);
    if (heading) { closeList(); out.push(`<h2>${inline(heading[2])}</h2>`); }
    else if (ordered) { if (list !== "ol") { closeList(); out.push("<ol>"); list = "ol"; } out.push(`<li>${inline(ordered[1])}</li>`); }
    else if (bullet) { if (list !== "ul") { closeList(); out.push("<ul>"); list = "ul"; } out.push(`<li>${inline(bullet[1])}</li>`); }
    else if (line.trim() === "---") { closeList(); out.push("<hr>"); }
    else if (line.trim()) { closeList(); out.push(`<p>${inline(line)}</p>`); }
    else closeList();
  }
  closeList();
  if (code !== null) out.push(`<pre>${code.join("\n")}</pre>`);
  return out.join("\n");
}

init().catch((error) => setVerdict("fail", "ERROR", "Could not load AccessProof", error.message));
