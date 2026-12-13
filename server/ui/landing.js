const $ = (id) => document.getElementById(id);

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) el.setAttribute(key, value);
  for (const child of children) if (child !== null && child !== undefined) el.append(child);
  return el;
}

function siteLabel(url) {
  const match = (url || "").match(/\/demo\/v(\d)\//);
  if (match) return `Version ${match[1]}`;
  try { return new URL(url).host.replace(/^www\./, ""); } catch { return url || ""; }
}

async function getJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(path);
  return response.json();
}

async function loadConfig() {
  const config = await getJson("/api/config");
  $("llm-pill").classList.add(config.llm_enabled ? "on" : "off");
  $("llm-text").textContent = config.llm_enabled ? `LLM: ${config.llm_label}` : "LLM off: using text matching";
}

async function loadScenarios() {
  const scenarios = await getJson("/api/scenarios");
  $("scenario-list").replaceChildren(...scenarios.map((s) => h("li", { class: "panel scenario" },
    h("h3", {}, s.title || s.name),
    h("p", {}, s.description || ""),
    h("span", { class: "hint meta" }, `${s.steps.length} steps · ${s.url.startsWith("/") ? "demo site" : siteLabel(s.url)}`),
    h("a", { class: "btn", href: `/app?scenario=${encodeURIComponent(s.name)}` }, "Open in the app"),
  )));
  return scenarios;
}

async function loadRecent(scenarios) {
  const runs = (await getJson("/api/runs")).filter((r) => r.status === "done" && r.verdict).slice(0, 5);
  if (!runs.length) return;
  const titles = Object.fromEntries(scenarios.map((s) => [s.name, s.title || s.name]));
  $("recent-rows").replaceChildren(...runs.map((r) => {
    const label = `${titles[r.scenario] || r.scenario} — ${siteLabel(r.url)}`;
    return h("tr", {},
      h("td", {}, label),
      h("td", {}, h("span", { class: `badge ${r.verdict === "PASS" ? "pass" : "fail"}` }, r.verdict)),
      h("td", {}, new Date(r.started_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })),
      h("td", {}, h("a", { class: "btn", href: `/app?run=${encodeURIComponent(r.id)}`, "aria-label": `Open ${label}` }, "Open")),
    );
  }));
  $("recent").hidden = false;
}

loadConfig().catch(() => { $("llm-text").textContent = "LLM status unavailable"; });
loadScenarios().then(loadRecent).catch(() => {});
