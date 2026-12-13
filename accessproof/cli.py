from __future__ import annotations

import argparse
import sys

from accessproof.config import Settings
from accessproof.regression import BaselineStore
from accessproof.runner import Runner, file_issue
from accessproof.scenario import find_scenario, list_scenarios


def _run(args: argparse.Namespace, settings: Settings) -> int:
    scenario = find_scenario(settings.scenarios_dir, args.scenario)
    result = Runner(settings, log=print).run(scenario, args.url, args.baseline)
    if result.regression and result.regression.regressions:
        print("\nRegressions:")
        for regression in result.regression.regressions:
            print(f"  [{regression.severity}] {regression.message}")
    if result.evidence and result.evidence.failure_screenshot:
        print(f"\nEvidence: {settings.runs_dir / result.id}")
    if args.issue and result.verdict == "FAIL":
        issue = file_issue(settings, result, dry_run=args.dry_run)
        if issue.created:
            print(f"\nIssue created: {issue.url}")
        else:
            print(f"\nIssue preview{' (GitHub error: ' + issue.error + ')' if issue.error else ''}:\n")
            print(issue.draft.title)
            print(issue.draft.body)
    print(f"\n{result.verdict}")
    return 0 if result.verdict == "PASS" else 1


def _serve(args: argparse.Namespace, settings: Settings) -> int:
    import uvicorn

    uvicorn.run("server.app:create_app", factory=True, host=args.host, port=args.port)
    return 0


def _baseline(args: argparse.Namespace, settings: Settings) -> int:
    store = BaselineStore(settings.baselines_dir)
    if args.action == "delete":
        print("deleted" if store.delete(args.scenario) else "no baseline")
        return 0
    for snapshot in store.list():
        print(f"{snapshot.scenario}\t{snapshot.created_at}\t{snapshot.url}")
    return 0


def _scenarios(args: argparse.Namespace, settings: Settings) -> int:
    for scenario in list_scenarios(settings.scenarios_dir):
        print(f"{scenario.name}\t{scenario.url}\t{scenario.description}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="accessproof", description="Accessibility regression testing agent")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Run a scenario with the mouse and the keyboard and compare with the baseline")
    run.add_argument("--scenario", default="login")
    run.add_argument("--url", help="Page to test; defaults to the scenario URL")
    run.add_argument("--baseline", choices=["auto", "save", "compare"], default="auto")
    run.add_argument("--issue", action="store_true", help="File a GitHub issue when the run fails")
    run.add_argument("--dry-run", action="store_true", help="Only print the issue")
    run.add_argument("--no-llm", action="store_true", help="Use heuristics instead of Claude")
    run.add_argument("--headed", action="store_true", help="Show the browser window")
    run.set_defaults(handler=_run)

    serve = sub.add_parser("serve", help="Start the test UI, the API and the demo site")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(handler=_serve)

    baseline = sub.add_parser("baseline", help="List or delete baselines")
    baseline.add_argument("action", choices=["list", "delete"])
    baseline.add_argument("--scenario", default="login")
    baseline.set_defaults(handler=_baseline)

    scenarios = sub.add_parser("scenarios", help="List scenarios")
    scenarios.set_defaults(handler=_scenarios)

    args = parser.parse_args(argv)
    settings = Settings.from_env()
    if getattr(args, "no_llm", False):
        settings = settings.with_overrides(use_llm=False)
    if getattr(args, "headed", False):
        settings = settings.with_overrides(headless=False)
    return args.handler(args, settings)


if __name__ == "__main__":
    sys.exit(main())
