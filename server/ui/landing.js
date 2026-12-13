const $ = (id) => document.getElementById(id);

async function getJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(path);
  return response.json();
}

getJson("/api/config").then((config) => {
  $("status-dot").classList.add(config.llm_enabled ? "on" : "off");
  const llm = config.llm_enabled ? config.llm_label : "LLM off, text matching";
  $("status-text").textContent = `Live · real Chromium · axe-core · ${llm}`;
}).catch(() => {});

getJson("/api/scenarios").then((scenarios) => {
  $("scenario-count").textContent = `· ${scenarios.length} scenarios ready`;
}).catch(() => {});

getJson("/api/runs").then((runs) => {
  const done = runs.find((r) => r.status === "done" && r.verdict);
  if (done) $("last-run").href = `/app?run=${encodeURIComponent(done.id)}`;
}).catch(() => {});
