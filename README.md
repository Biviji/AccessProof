<div align="center">

<img src="docs/images/cover.webp" alt="AccessProof: catch the release that locks people out. A sign-in form where Tab reaches Email and Password, then skips the Sign in button: mouse PASS, keyboard FAIL." width="100%" />

# AccessProof

**Catch the release that locks blind and keyboard users out.**

<sub>Built for **Agent Stack 48: AI Agents Hackathon** · Human+Tech Week track</sub>

AccessProof is an AI agent that tests a website the way people with disabilities use it. It runs
a real task, such as signing in, once with a mouse and once with only the keyboard. It reads the
page the way a screen reader does, compares everything with the last good version, and shows
what an update broke, with evidence and a fix.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-Chromium-2EAD33?logo=playwright&logoColor=white)
![axe-core](https://img.shields.io/badge/axe--core-WCAG-663399)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Gemini](https://img.shields.io/badge/Gemini-free%20tier-8E75B2?logo=googlegemini&logoColor=white)
![Claude](https://img.shields.io/badge/Claude-Opus%205.5-D97757?logo=anthropic&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white)
![Tests](https://img.shields.io/badge/tests-51-success)

**[The problem](#1-the-problem)** · **[Demo](#3-the-demo-one-small-change-one-locked-door)** · **[How it works](#5-how-it-works)** · **[The AI part](#6-the-ai-part)** · **[Run it](#7-run-it)** · **[Slides (PDF)](docs/AccessProof-slides.pdf)**

<table>
  <tr>
    <td width="50%"><img src="docs/images/fail-overview.webp" alt="A failed run: the Sign in button is not reachable with the keyboard, with the suggested fix and the changes since the baseline" /></td>
    <td width="50%"><img src="docs/images/tab-walk.gif" alt="Animation of every Tab press: focus moves from Password to the eye button and then skips Sign in" /></td>
  </tr>
  <tr>
    <td align="center"><sub>What broke, why, and how to fix it</sub></td>
    <td align="center"><sub>Every Tab press, recorded: focus skips "Sign in"</sub></td>
  </tr>
</table>

</div>

---

## Contents

1. [The problem](#1-the-problem)
2. [What AccessProof does](#2-what-accessproof-does)
3. [The demo: one small change, one locked door](#3-the-demo-one-small-change-one-locked-door)
4. [Real websites](#4-real-websites)
5. [How it works](#5-how-it-works)
6. [The AI part](#6-the-ai-part)
7. [Run it](#7-run-it)
8. [Write your own scenario](#8-write-your-own-scenario)
9. [Use it in CI: CLI and API](#9-use-it-in-ci-cli-and-api)
10. [Configuration](#10-configuration)
11. [Testing](#11-testing)
12. [Code structure](#12-code-structure)
13. [Tech stack](#13-tech-stack)
14. [Design decisions](#14-design-decisions)
15. [Limitations and roadmap](#15-limitations-and-roadmap)

---

## 1. The problem

About **1 in 6 people** in the world live with a significant disability (WHO). Many of them never
touch a mouse:

- **Blind people** use a screen reader that reads the page aloud and moves through it by element:
  "Email, edit text", "Sign in, button".
- **People with motor disabilities** use the keyboard, a switch or voice control, all of which move
  through the page the way the Tab key does.
- **People with low vision** zoom in and follow the visible focus ring to know where they are.

For all of them, a page only works if every control can be **reached with the keyboard**, is
**announced correctly** and **shows where focus is**. Those properties break silently, in releases
that look harmless:

> A developer restyles the "Sign in" button and swaps the `<button>` for a `<div>` with a click
> handler. It looks identical and works with a mouse, so the designer is happy, the QA engineer
> clicks it and the end-to-end tests pass. But Tab now jumps over it, Enter does nothing, and a
> screen reader no longer calls it a button. **Blind and keyboard users can no longer sign in.**
> Nobody notices until someone complains.

Existing tools miss this:

- **End-to-end tests** (Playwright, Cypress, Selenium) click with a virtual mouse, so the `<div>`
  still "works".
- **Accessibility scanners** (axe, Lighthouse, WAVE) check rules one page at a time. They don't
  try to finish the task with a keyboard, and they don't know what the page looked like before the
  release.
- **Manual audits** find it, but they are slow and expensive, so they happen once a year rather
  than once a release.

## 2. What AccessProof does

```mermaid
flowchart LR
  S["Scenario<br/>'sign in with email<br/>and password'"] --> M["Mouse run<br/>AI finds elements<br/>by meaning"]
  S --> K["Keyboard run<br/>Tab · Enter · Space<br/>only"]
  M --> A["Screen reader view<br/>accessibility tree<br/>+ axe-core"]
  K --> A
  A --> R{"Compare with<br/>the last good<br/>version"}
  B[("Baseline")] --> R
  R -- "nothing broke" --> P["PASS"]
  R -- "regression" --> F["FAIL<br/>what broke · evidence<br/>steps to reproduce · fix"]
```

1. **Runs a real task as a person would.** A scenario is a list of plain steps: *type into "Email
   field"*, *activate "Sign in button"*. The agent looks at a screenshot and the page structure and
   finds each element by meaning, not by a CSS selector, so the test survives redesigns.
2. **Does it again with the keyboard only.** Focus starts at the top of the page. The agent presses
   Tab, reads `document.activeElement` after every press, and activates controls with Enter or
   Space. If Tab never reaches the element it needs, the task has failed for a keyboard user.
3. **Reads the page like a screen reader.** It reads the full accessibility tree through the Chrome
   DevTools Protocol and runs axe-core, then the LLM writes a concrete fix for each violation.
4. **Compares with the last good version.** The first passing run is saved as a baseline: roles,
   names, the Tab order, axe rules and the scenario result. Later runs report exactly what changed:
   *"Sign in" was a button and is now plain text*.
5. **Proves it.** A screenshot of the moment focus should have reached the element, an animation of
   every Tab press, videos of both runs, browser logs, steps to reproduce and a suggested fix. The
   same report can be filed as a GitHub issue.

## 3. The demo: one small change, one locked door

The app ships with a demo login page in two versions:

| | Version 1 (before the update) | Version 2 (after the update) |
|---|---|---|
| "Sign in" | `<button type="submit">` | `<div class="btn">` with a click handler |
| Eye icon (show password) | `aria-label="Show password"` | no accessible name |
| Password field | visible focus ring | `outline: none` |
| With a mouse | works | **still works** |

**Step 1: run Version 1.** Both runs sign in, and the run is saved as the baseline.

**Step 2: run Version 2.** The mouse run still signs in. The keyboard run fails:

<p align="center">
  <img src="docs/images/fail-overview.webp" alt="Overview of the failed run" width="100%">
</p>

**The keyboard path, press by press.** Focus goes Email → Password → the eye button → *skips
"Sign in"* → "Forgot password?". The password field gets no visible focus ring either:

<p align="center">
  <img src="docs/images/steps.webp" alt="Steps tab: the mouse run passes, the keyboard run fails at Sign in, with the focus path" width="100%">
</p>

**The evidence**, taken at the moment focus should have reached the button. Red dashed: the
element Tab skipped. Green: where focus went instead.

<p align="center">
  <img src="docs/images/focus-missed.webp" alt="Screenshot: red dashed box around Sign in, green box around Forgot password" width="80%">
</p>

**What changed since the baseline**, in terms a developer can act on:

<p align="center">
  <img src="docs/images/changes.webp" alt="Changes tab: six regressions, from button to StaticText, reachable to skipped, and a new axe violation" width="100%">
</p>

**What a screen reader sees**, with an AI-written fix for each axe-core violation:

<p align="center">
  <img src="docs/images/screen-reader.webp" alt="Screen reader tab: the eye button has no name; the fix adds aria-label Show password" width="100%">
</p>

## 4. Real websites

AccessProof works on any site, not only the demo. It ships with two public practice sites built
for test automation:

| Scenario | Site | Result |
|---|---|---|
| `saucedemo-login` | Swag Labs (saucedemo.com) | **PASS**, with a real finding: the Username, Password and Login fields show no visible focus indicator. axe-core also reports no `<h1>` and content outside landmarks. |
| `the-internet-login` | The Internet (the-internet.herokuapp.com) | **PASS**, with 3 moderate axe-core findings (heading order, no `<h1>`, landmarks) |

<p align="center">
  <img src="docs/images/real-site.webp" alt="A passing run on Swag Labs with problems worth fixing" width="100%">
</p>

Pick **Custom URL** to point a scenario at another site. A new kind of task, such as checkout or
search, is a short JSON file ([section 8](#8-write-your-own-scenario)).

## 5. How it works

| # | Module | What it does |
|---|---|---|
| 1 | **Browser agent**<br/>`browser_agent.py` `locator.py` `dom.py` | Opens Chromium with Playwright, takes a screenshot and a simplified DOM, and asks the LLM which element a step means. Acts with `fill`, `click`, `check`, `press`. **Guardrail:** at most 3 attempts per step, then it stops and reports. It never clicks at random. |
| 2 | **Keyboard navigator**<br/>`keyboard.py` | Repeats the scenario with Tab, Enter and Space only. Reports an element Tab never reaches (critical), a focus trap, focus lost to the page body, and a focused element with no visible focus indicator. |
| 3 | **Accessibility tree analyzer**<br/>`a11y_tree.py` | Reads the full AX tree with CDP `Accessibility.getFullAXTree`, runs axe-core, and gets a fix for each violation from the LLM, or from a per-rule template when there is no LLM. |
| 4 | **Regression detector**<br/>`regression.py` | Saves a JSON baseline and reports changed roles (button → text), elements Tab no longer reaches, lost names, new axe rules, a scenario that used to pass, and a changed focus order. |
| 5 | **Evidence recorder**<br/>`evidence.py` | Records a video per run, a screenshot after every Tab press, an annotated GIF, the failure-moment screenshot, console messages, page errors and network requests. |
| 6 | **GitHub integration**<br/>`github_integration.py` | The LLM writes the issue: title, steps to reproduce (including how many times to press Tab), expected and actual behaviour, impact and fix. It uploads the evidence and files the issue with the labels `bug`, `accessibility` and `priority-high`. Without a token it returns a preview. |

```mermaid
flowchart TB
  UI["Test UI<br/>(plain HTML/CSS/JS)"] -- "POST /api/runs" --> API["FastAPI server"]
  CLI["CLI<br/>python -m accessproof run"] --> RUN
  API --> RUN["Runner"]
  RUN --> M1["1 · Browser agent"] --> M2["2 · Keyboard navigator"] --> M3["3 · AX tree + axe-core"] --> M4["4 · Regression detector"] --> M5["5 · Evidence"]
  M5 -.-> M6["6 · GitHub issue"]
  M1 & M3 & M6 <--> LLM["LLM<br/>Gemini · Claude · Groq · Ollama · …"]
  M1 & M2 & M3 <--> CH["Chromium<br/>(Playwright + CDP)"]
  M4 <--> BL[("baselines/*.json")]
  M5 --> RD[("runs/&lt;id&gt;/<br/>result.json · png · gif · webm")]
```

`runner.py` runs the modules in order and writes `data/runs/<id>/result.json`. `server/` serves
the test UI, the JSON API and the demo site.

## 6. The AI part

The LLM does three jobs, and each has a deterministic fallback, so the agent never depends on the
model being available:

| Job | What the LLM gets | What it returns | Without an LLM |
|---|---|---|---|
| **Find elements by meaning** | the step ("Sign in button"), a screenshot and a numbered list of candidate elements | the chosen element ID and a reason, as JSON checked against a schema | a scorer that matches text, label, role and type |
| **Fix accessibility violations** | the axe-core violation, the failing HTML and the page screenshot | an explanation and the corrected HTML | a fix template for each axe rule |
| **Write the bug report** | the regression, the focus path and the evidence | title, steps, expected and actual, impact, fix | a template report |

Guardrails:

- **Structured output only.** Every answer is validated against a Pydantic model. An invalid reply
  gets one repair attempt, then the fallback.
- **The model can only choose, not invent.** It picks from element IDs the agent found on the
  page, so it can't send the browser to a made-up selector. If nothing fits, it says so, and the
  step fails with a clear message instead of a random click.
- **Few, cheap calls.** The keyboard run reuses the mouse run's lookups, so a full run makes about
  4 LLM calls.
- **Resilient.** Busy providers (429, 503, timeouts) are retried. A model that rejects images falls
  back to text only. Claude calls use the server-side refusal fallback.

Any of these providers works, set with one line in `.env`:

| Provider | Cost | Key | Default model |
|---|---|---|---|
| `gemini` | free tier | `GEMINI_API_KEY` from [AI Studio](https://aistudio.google.com/apikey) | `gemini-3.1-flash-lite` |
| `ollama` | free, runs locally | none (`ollama pull qwen2.5vl:7b`) | `qwen2.5vl:7b` |
| `groq` | free tier | `GROQ_API_KEY` | `openai/gpt-oss-120b` (text only) |
| `openrouter` | free models available | `OPENROUTER_API_KEY` | set `ACCESSPROOF_LLM_MODEL` |
| `anthropic` | paid | `ANTHROPIC_API_KEY` or `ant auth login` | `claude-opus-5-5` |
| `openai-compatible` | any | `ACCESSPROOF_LLM_API_KEY` | set the model and base URL |

## 7. Run it

### Locally

```powershell
git clone https://github.com/Biviji/AccessProof
cd AccessProof
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python -m playwright install chromium
copy .env.example .env        # add GEMINI_API_KEY (optional)
.\.venv\Scripts\python -m accessproof serve
```

Open http://127.0.0.1:8000, run **Version 1**, then **Version 2**. On macOS or Linux use
`.venv/bin/` instead of `.\.venv\Scripts\`. If port 8000 is taken, use `serve --port 8010` and
set `ACCESSPROOF_BASE_URL=http://127.0.0.1:8010`. Set `ACCESSPROOF_HEADLESS=false` to watch the
agent work in a browser window.

### With Docker

```bash
docker build -t accessproof .
docker run -p 7860:7860 -e GEMINI_API_KEY=your-key accessproof
```

Open http://127.0.0.1:7860. The image starts in **public mode**: it only tests public websites and
its own demo pages, refuses private and internal addresses (`localhost`, `10.x`, `192.168.x`, cloud
metadata), and queues at most three runs. A full run peaks at about 120 MB of memory.

### On Render (free)

[Deploy to Render](https://render.com/deploy?repo=https://github.com/Biviji/AccessProof) reads
[`render.yaml`](render.yaml), builds the Dockerfile on the free plan and asks for
`GEMINI_API_KEY`. Without a key the demo still works, with text matching and fix templates. The
free plan sleeps after 15 minutes without visitors, so the first visit can take about a minute.

## 8. Write your own scenario

Scenarios are JSON files in `scenarios/`. Targets are plain descriptions, not selectors:

```json
{
  "name": "login",
  "title": "Login (demo site)",
  "description": "Sign in with an email and a password",
  "url": "/demo/v1/login",
  "steps": [
    {"action": "fill", "target": "Email field", "value": "test@example.com"},
    {"action": "fill", "target": "Password field", "value": "correct-horse-battery"},
    {"action": "click", "target": "Sign in button"},
    {"action": "expect_text", "value": "Welcome back"}
  ]
}
```

Actions: `fill`, `click`, `check`, `press`, `expect_text`, `expect_url`. A relative `url` is
resolved against the server, and a full URL tests an external site.

## 9. Use it in CI: CLI and API

```powershell
python -m accessproof run --url http://127.0.0.1:8000/demo/v1/login          # PASS, saves the baseline
python -m accessproof run --url http://127.0.0.1:8000/demo/v2/login --issue --dry-run
python -m accessproof run --scenario saucedemo-login --baseline compare --headed
python -m accessproof baseline list|delete
python -m accessproof scenarios
```

`run` exits with code 1 when the verdict is FAIL, so it can block a merge in a CI pipeline, just
like a failing unit test.

| Method | Path | |
|---|---|---|
| GET | `/api/config` | LLM status and demo URLs |
| GET | `/api/scenarios` | Scenarios |
| POST | `/api/runs` | Start a run: `{"scenario", "url", "baseline_mode"}` |
| GET | `/api/runs`, `/api/runs/{id}` | Run list; run status with the live log and the result |
| POST | `/api/runs/{id}/issue` | `{"dry_run": true}` for a preview, `false` to file the issue |
| GET, DELETE | `/api/baselines[/{scenario}]` | Baselines |
| GET | `/artifacts/{id}/...` | Screenshots, GIF, videos, `result.json` |

## 10. Configuration

Everything comes from environment variables or `.env` (see [`.env.example`](.env.example)).

| Variable | Default | Purpose |
|---|---|---|
| `ACCESSPROOF_LLM_PROVIDER` | `anthropic` | `gemini`, `ollama`, `groq`, `openrouter`, `openai-compatible` or `anthropic` |
| `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY` | | Key for the chosen provider |
| `ACCESSPROOF_LLM_MODEL` | provider default | Model name |
| `ACCESSPROOF_LLM_BASE_URL`, `ACCESSPROOF_LLM_API_KEY`, `ACCESSPROOF_LLM_VISION` | provider default | Overrides for any OpenAI-compatible server |
| `ACCESSPROOF_USE_LLM` | `true` | `false` forces the fallbacks |
| `ACCESSPROOF_HEADLESS` | `true` | `false` shows the browser window |
| `ACCESSPROOF_PUBLIC_MODE` | `false` (`true` in Docker) | Only public websites, at most three queued runs |
| `ACCESSPROOF_DATA_DIR` | `data` | Runs, baselines, videos and screenshots |
| `ACCESSPROOF_BASE_URL` | `http://127.0.0.1:8000` | Base for relative scenario URLs from the CLI |
| `GITHUB_TOKEN`, `GITHUB_REPO` | | Issues and Contents read/write; `owner/name` |

## 11. Testing

```powershell
.\.venv\Scripts\python -m pytest
```

There are **51 tests**. They start the demo site on a free port and drive a **real Chromium**
against it, with the LLM turned off, so they need no keys and give the same result every time.
They cover the mouse and keyboard runs on both versions, focus traps and lost focus, the AX tree
and axe-core, baseline comparison, the evidence images, the LLM client (with a mocked transport:
schema repair, retries, the image fallback), GitHub issues (mocked API), the HTTP API and the
public-mode URL guard.

## 12. Code structure

```
accessproof/
  runner.py              runs modules 1-6, writes result.json
  browser.py             Chromium launch, one window per visible run
  browser_agent.py       module 1: mouse run, 3-attempt guardrail
  dom.py · locator.py    page snapshot, element finding (LLM or scorer)
  keyboard.py            module 2: Tab walk, focus checks
  a11y_tree.py           module 3: CDP AX tree, axe-core, fixes
  regression.py          module 4: baseline save and compare
  evidence.py            module 5: frames, GIF, failure screenshot, logs
  github_integration.py  module 6: issue writing and filing
  llm.py                 Claude SDK and OpenAI-compatible client, validation, retries
  config.py · scenario.py · urlguard.py · cli.py
server/
  app.py                 FastAPI: API, artifacts, UI
  demo/                  demo login, version 1 and version 2
  ui/                    test UI (index.html, style.css, app.js)
scenarios/               login, saucedemo-login, the-internet-login
tests/                   51 tests
```

## 13. Tech stack

| Layer | Technology |
|---|---|
| Agent | Python 3.12, Playwright (sync API, Chromium), Chrome DevTools Protocol |
| Accessibility | axe-core, CDP `Accessibility.getFullAXTree` |
| AI | Gemini (OpenAI-compatible API), Claude (`anthropic` SDK, structured output), Groq, OpenRouter, Ollama |
| Server | FastAPI, uvicorn |
| UI | plain HTML, CSS and JavaScript, no build step, and itself accessible: real buttons, labels, ARIA tabs, visible focus, live regions |
| Evidence | Pillow (annotated screenshots, GIF), Playwright video |
| Deploy | Docker (official Playwright image), Render |
| Tests | pytest |

## 14. Design decisions

| # | Decision | Instead of | Main reason |
|---|---|---|---|
| 1 | Run the **whole task** with the keyboard | checking single rules | a page can pass every rule and still be impossible to use |
| 2 | Find elements **by meaning** (LLM + screenshot) | CSS selectors | tests survive redesigns and read like the task a person does |
| 3 | The LLM **chooses from found elements** | generating selectors or coordinates | it can't hallucinate a target, and a failure is explicit |
| 4 | **Compare with a baseline** | an absolute score | teams care about what this release broke, not the old backlog |
| 5 | A **fallback** for every LLM job | requiring a model | runs in CI with no keys, and tests are deterministic |
| 6 | Free providers through the **OpenAI-compatible API** | one vendor | anyone can try it at no cost; Claude stays one setting away |
| 7 | **Evidence first** (screenshot, GIF, video, steps) | a text report | a developer believes what they can see, and reproduces it in seconds |
| 8 | **Public mode** in the Docker image | an open URL box | a hosted demo must not become a proxy into private networks |

## 15. Limitations and roadmap

- **Chromium only.** Firefox and WebKit handle focus slightly differently; Playwright supports both,
  so they are the next step.
- **Keyboard and AX tree, not a real screen reader.** The agent reads what a screen reader would
  get from the browser. Testing with NVDA or VoiceOver themselves is not automated yet.
- **One flow per scenario.** Multi-page journeys like checkout work but need longer scenarios.
  Recording a scenario by clicking through the page is planned.
- **Coming next:** a GitHub Action that comments on pull requests, colour contrast and zoom (200%
  and 400%) checks, and LLM-written scenarios from a one-line goal ("buy the cheapest item").
