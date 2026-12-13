from accessproof.browser import open_session
from accessproof.keyboard import KeyboardNavigator
from accessproof.scenario import Scenario, Step

TRAP_PAGE = """<!DOCTYPE html><html lang="en"><body>
<label for="a">First</label><input id="a">
<label for="b">Second</label><input id="b">
<button id="go">Continue</button>
<script>
document.getElementById('b').addEventListener('keydown', e => {
  if (e.key === 'Tab') { e.preventDefault(); document.getElementById('a').focus(); }
});
</script></body></html>"""


def test_keyboard_only_login_passes_on_v1(settings, locator, login_scenario, base_url):
    frames = []
    with open_session(settings) as session:
        navigator = KeyboardNavigator(settings, locator, frame_sink=lambda label, png, meta: frames.append(meta))
        run = navigator.run(session.page, login_scenario, f"{base_url}/demo/v1/login")
    assert run.status == "pass", run.error
    assert [step.status for step in run.steps] == ["pass"] * 4
    assert run.steps[2].activation_key == "Enter"
    assert [stop.element.display_name for stop in run.focus_path] == ["Email", "Password", "Show password", "Sign in"]
    assert not [issue for issue in run.issues if issue.severity == "critical"]
    assert sum(1 for meta in frames if meta["kind"] == "tab") == 4


def test_keyboard_detects_unreachable_div_button_on_v2(settings, locator, login_scenario, base_url):
    with open_session(settings) as session:
        run = KeyboardNavigator(settings, locator).run(session.page, login_scenario, f"{base_url}/demo/v2/login")
    assert run.status == "fail"
    assert run.steps[2].status == "fail"
    assert run.steps[3].status == "skipped"
    unreachable = [issue for issue in run.issues if issue.kind == "unreachable"]
    assert len(unreachable) == 1
    issue = unreachable[0]
    assert issue.severity == "critical"
    assert issue.element.tag == "div" and issue.element.display_name == "Sign in"
    assert issue.expected_after is not None
    assert issue.actual_next.display_name == "Forgot password?"
    assert "Sign in" not in [el.display_name for el in run.reachable]


def test_keyboard_flags_missing_focus_indicator_on_v2(settings, locator, login_scenario, base_url):
    with open_session(settings) as session:
        run = KeyboardNavigator(settings, locator).run(session.page, login_scenario, f"{base_url}/demo/v2/login")
    flagged = [issue.element.display_name for issue in run.issues if issue.kind == "no_focus_indicator"]
    assert flagged == ["Password"]


def test_keyboard_detects_focus_trap(settings, locator):
    scenario = Scenario(name="trap", steps=[Step(action="click", target="Continue button")])
    with open_session(settings) as session:
        session.page.route("http://trap.test/", lambda route: route.fulfill(body=TRAP_PAGE, content_type="text/html"))
        run = KeyboardNavigator(settings, locator).run(session.page, scenario, "http://trap.test/")
    assert run.status == "fail"
    assert run.issues[0].kind == "focus_trap"
