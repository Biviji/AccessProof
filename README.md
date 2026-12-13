# AccessProof

Accessibility regression testing agent. It walks through user scenarios the way people do, including with the keyboard only, and finds what an update broke for people with disabilities.

Most accessibility scanners check single rules: an image without `alt`, a button without a name. They don't check whether a person can actually finish a task. AccessProof runs the whole scenario (for example, signing in) twice: once as a mouse user and once with only Tab, Enter and Space. It reads the accessibility tree, checks it with axe-core, and compares everything with a baseline saved before the release. When something breaks, it records evidence and writes a GitHub issue.

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python -m playwright install chromium
copy .env.example .env            # optional: Claude and GitHub settings
.\.venv\Scripts\python -m accessproof serve
```

Open http://127.0.0.1:8000 (if that port is taken, use `serve --port 8010` and set `ACCESSPROOF_BASE_URL` to match).

1. Choose **Version 1 (before update)** and click **Run Agent**. The agent signs in with the mouse and with the keyboard, and the run shows **PASS**. This first passing run becomes the baseline.
2. Choose **Version 2 (after update)**, where the "Sign in" `<button>` became a `<div>`, and click **Run Agent**. Tab skips the button and the run shows **FAIL**, with the regressions, a screenshot of the moment focus should have reached the button, and a GIF of every Tab press.
3. Click **Preview issue**, or **Create issue** if GitHub is configured.

Everything works without an LLM and without GitHub: element matching and fix suggestions fall back to heuristics, and issues are shown as a preview.

## Choosing an LLM (free options included)

Set `ACCESSPROOF_LLM_PROVIDER` in `.env` and add that provider's key:

| Provider | Cost | Key | Default model | Screenshots |
|---|---|---|---|---|
| `gemini` | free tier | `GEMINI_API_KEY` from https://aistudio.google.com/apikey | `gemini-3.1-flash-lite` | yes |
| `ollama` | free, runs on your PC | none: install Ollama, then `ollama pull qwen2.5vl:7b` | `qwen2.5vl:7b` | yes |
| `groq` | free tier | `GROQ_API_KEY` | `openai/gpt-oss-120b` | no (sends the page structure as text) |
| `openrouter` | free models available | `OPENROUTER_API_KEY` | set `ACCESSPROOF_LLM_MODEL` | depends on the model |
| `openai-compatible` | any | `ACCESSPROOF_LLM_API_KEY` | set `ACCESSPROOF_LLM_MODEL` and `ACCESSPROOF_LLM_BASE_URL` | set `ACCESSPROOF_LLM_VISION` |
| `anthropic` | paid | `ANTHROPIC_API_KEY` or `ant auth login` | `claude-opus-5-5` | yes |

Every provider except Claude goes through the OpenAI-compatible chat API. The app asks for JSON matching a schema, checks the reply, and asks once more if the reply is invalid. Busy providers (503, 429, timeouts) are retried twice. A model that rejects images automatically falls back to text only. The keyboard run reuses the mouse run's element lookups, so a run makes about 4 LLM calls. If a model name is wrong, the run log lists the models the provider has.

## Configuration

All settings come from environment variables or `.env`. Never commit `.env`.

| Variable | Default | Purpose |
|---|---|---|
| `ACCESSPROOF_LLM_PROVIDER` | `anthropic` | `gemini`, `ollama`, `groq`, `openrouter`, `openai-compatible` or `anthropic` |
| `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY` | | Key for the chosen provider |
| `ACCESSPROOF_LLM_MODEL` | provider default | Model name |
| `ACCESSPROOF_LLM_BASE_URL`, `ACCESSPROOF_LLM_API_KEY`, `ACCESSPROOF_LLM_VISION` | provider default | Overrides for any OpenAI-compatible server |
| `ACCESSPROOF_USE_LLM` | `true` | `false` forces the heuristics |
| `ACCESSPROOF_HEADLESS` | `true` | `false` shows the browser |
| `ACCESSPROOF_DATA_DIR` | `data` | Runs, baselines, videos and screenshots |
| `ACCESSPROOF_BASE_URL` | `http://127.0.0.1:8000` | Base for relative scenario URLs from the CLI |
| `GITHUB_TOKEN` | | Token with the Issues and Contents read/write permissions |
| `GITHUB_REPO` | | `owner/name` |

Claude calls turn on the server-side refusal fallback (`fallbacks: "default"`), so a declined request is retried on a fallback model instead of failing. Any Claude error falls back to the heuristics and is listed in the run result.

## How it works

| # | Module | What it does |
|---|---|---|
| 1 | Browser agent (`accessproof/browser_agent.py`, `locator.py`, `dom.py`) | Opens headless Chromium with Playwright. Takes a screenshot and a simplified DOM, then finds the element a step describes ("Sign in button") by meaning: Claude reads both, or a heuristic matches text and role. Acts with `fill`, `click`, `check`, `press`. Tries each step at most 3 times, then stops and reports instead of clicking at random. |
| 2 | Keyboard navigator (`accessproof/keyboard.py`) | Runs the same scenario with the keyboard only. Starts with focus at the top of the page and reads `document.activeElement` after every Tab. Reports elements Tab never reaches (critical), focus traps, focus lost to the page body, and focused elements with no visible focus indicator. Activates elements with Enter or Space and types into fields. |
| 3 | Accessibility tree analyzer (`accessproof/a11y_tree.py`) | Reads the full accessibility tree through the Chrome DevTools Protocol, runs axe-core, and suggests a fix for each violation. For example, an icon-only button with an eye icon gets `aria-label="Show password"`. |
| 4 | Regression detector (`accessproof/regression.py`) | Saves a JSON baseline: interactive accessibility nodes, Tab order, scenario results and axe rules. Later runs are compared with it: a changed role (button → plain text), an element Tab no longer reaches, a lost name, a new axe rule, a scenario that used to pass, a changed focus order. |
| 5 | Evidence recorder (`accessproof/evidence.py`) | Records a video of each run, a screenshot after every Tab press, an annotated GIF (green: focus, red dashed: the missed target), console messages, page errors and network requests, and a screenshot of the moment focus should have reached the element. |
| 6 | GitHub integration (`accessproof/github_integration.py`) | Writes the issue: title, steps to reproduce (including how many times to press Tab), expected and actual behaviour, impact, a suggested fix and the evidence. Uploads the evidence to the `accessproof-evidence` branch and creates the issue with the labels `bug`, `accessibility` and `priority-high`. |

`accessproof/runner.py` runs the modules in order and writes `data/runs/<id>/result.json`. `server/` serves the test UI, the JSON API and the demo site.

## CLI

```powershell
.\.venv\Scripts\python -m accessproof run --url http://127.0.0.1:8000/demo/v1/login        # PASS, saves the baseline
.\.venv\Scripts\python -m accessproof run --url http://127.0.0.1:8000/demo/v2/login --issue --dry-run
.\.venv\Scripts\python -m accessproof run --baseline save|compare|auto --no-llm --headed
.\.venv\Scripts\python -m accessproof baseline list|delete
.\.venv\Scripts\python -m accessproof scenarios
```

`run` exits with code 1 when the verdict is FAIL, so it can gate a CI job. The demo site has to be running (`serve`) to test the demo URLs.

## Scenarios

Scenarios are JSON files in `scenarios/`. Targets are plain descriptions, not selectors:

```json
{
  "name": "login",
  "url": "/demo/v1/login",
  "steps": [
    {"action": "fill", "target": "Email field", "value": "test@example.com"},
    {"action": "fill", "target": "Password field", "value": "correct-horse-battery"},
    {"action": "click", "target": "Sign in button"},
    {"action": "expect_text", "value": "Welcome back"}
  ]
}
```

Actions: `fill`, `click`, `check`, `press`, `expect_text`, `expect_url`.

## API

| Method | Path | |
|---|---|---|
| GET | `/api/config` | Claude and GitHub status, demo URLs |
| GET | `/api/scenarios` | Scenarios |
| POST | `/api/runs` | Start a run: `{"scenario", "url", "baseline_mode"}` |
| GET | `/api/runs`, `/api/runs/{id}` | Run list, run status with the live log and the result |
| POST | `/api/runs/{id}/issue` | `{"dry_run": true}` for a preview, `false` to create the issue |
| GET/DELETE | `/api/baselines[/{scenario}]` | Baselines |
| GET | `/artifacts/{id}/...` | Screenshots, GIFs, videos, `result.json` |

## Tests

```powershell
.\.venv\Scripts\python -m pytest
```

The tests start the demo site on a free port and run real Chromium with the heuristics, so they need neither Claude nor GitHub. The GitHub API is mocked.

## Deploy (Docker / Hugging Face Spaces)

The image runs the agent headless with a real Chromium, so it needs a host that runs containers (Vercel and Streamlit Cloud cannot).

```bash
docker build -t accessproof .
docker run -p 7860:7860 -e GEMINI_API_KEY=your-key accessproof
```

The image starts in public mode (`ACCESSPROOF_PUBLIC_MODE=true`): it only tests public websites and its own demo pages, refuses private and internal addresses, and queues at most three runs.

On Render, open https://render.com/deploy?repo=https://github.com/Biviji/AccessProof : it reads `render.yaml`, builds the Dockerfile on the free plan and asks for `GEMINI_API_KEY`. A run fits in the free plan's 512 MB (about 120 MB at peak). Without a key the demo still works, using text matching and fix templates.
