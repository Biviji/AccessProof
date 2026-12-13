from accessproof.a11y_tree import AccessibilityAnalyzer
from accessproof.browser import open_browser, open_session
from accessproof.browser_agent import BrowserAgent
from accessproof.keyboard import KeyboardNavigator, tab_sweep
from accessproof.llm import LLM
from accessproof.regression import BaselineStore, build_snapshot, compare


def _snapshot(settings, locator, scenario, url):
    with open_browser(settings) as launcher:
        with launcher.session() as session:
            mouse = BrowserAgent(settings, locator).run(session.page, scenario, url)
        with launcher.session() as session:
            keyboard = KeyboardNavigator(settings, locator).run(session.page, scenario, url)
        with launcher.session() as session:
            session.page.goto(url)
            report = AccessibilityAnalyzer(LLM(settings)).analyze(session.page)
            order = tab_sweep(session.page)
    return build_snapshot(scenario.name, url, mouse, keyboard, report, order)


def test_tab_sweep_lists_v1_order(settings, base_url):
    with open_session(settings) as session:
        session.page.goto(f"{base_url}/demo/v1/login")
        names = [el.display_name for el in tab_sweep(session.page)]
    assert names == ["Email", "Password", "Show password", "Sign in", "Forgot password?"]


def test_same_version_has_no_regressions(settings, locator, login_scenario, base_url):
    url = f"{base_url}/demo/v1/login"
    baseline = _snapshot(settings, locator, login_scenario, url)
    report = compare(baseline, _snapshot(settings, locator, login_scenario, url))
    assert report.status == "pass"
    assert report.regressions == []


def test_v2_regressions_against_v1_baseline(settings, locator, login_scenario, base_url):
    store = BaselineStore(settings.baselines_dir)
    store.save(_snapshot(settings, locator, login_scenario, f"{base_url}/demo/v1/login"))
    baseline = store.load("login")
    assert baseline is not None and baseline.keyboard_status == "pass"
    report = compare(baseline, _snapshot(settings, locator, login_scenario, f"{base_url}/demo/v2/login"))
    assert report.status == "fail"
    kinds = {(r.kind, r.element) for r in report.regressions}
    assert ("scenario", "keyboard scenario") in kinds
    assert ("semantics", "Sign in") in kinds
    assert ("keyboard", "Sign in") in kinds
    assert ("axe", "button-name") in kinds
    assert ("semantics", "Show password") in kinds
    sign_in = next(r for r in report.regressions if r.kind == "semantics" and r.element == "Sign in")
    assert sign_in.severity == "critical" and sign_in.before == "role=button"
    assert ("scenario", "mouse scenario") not in kinds


def test_store_round_trip_and_delete(settings, locator, login_scenario, base_url):
    store = BaselineStore(settings.baselines_dir)
    assert store.load("login") is None
    store.save(_snapshot(settings, locator, login_scenario, f"{base_url}/demo/v1/login"))
    assert [s.scenario for s in store.list()] == ["login"]
    assert store.delete("login") and store.load("login") is None
