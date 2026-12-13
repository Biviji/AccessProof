from accessproof.browser import open_session
from accessproof.browser_agent import BrowserAgent
from accessproof.dom import DomElement
from accessproof.locator import heuristic_locate
from accessproof.scenario import Scenario, Step


def _element(**data) -> DomElement:
    return DomElement(ap_id=str(data.pop("ap_id", 1)), tag=data.pop("tag", "input"), **data)


def test_heuristic_prefers_input_over_label():
    elements = [
        _element(ap_id=1, tag="label", text="Email"),
        _element(ap_id=2, tag="input", type="email", label="Email"),
        _element(ap_id=3, tag="input", type="password", label="Password"),
    ]
    assert heuristic_locate(elements, "Email field", "fill").element.ap_id == "2"
    assert heuristic_locate(elements, "Password field", "fill").element.ap_id == "3"


def test_heuristic_matches_div_button_by_text():
    elements = [_element(ap_id=1, tag="input", type="password", label="Password"), _element(ap_id=2, tag="div", text="Sign in")]
    assert heuristic_locate(elements, "Sign in button", "click").element.ap_id == "2"


def test_heuristic_refuses_to_guess():
    elements = [_element(ap_id=1, tag="input", type="email", label="Email")]
    assert heuristic_locate(elements, "Delete account button", "click").element is None


def test_login_passes_on_v1(settings, locator, login_scenario, base_url):
    with open_session(settings) as session:
        run = BrowserAgent(settings, locator).run(session.page, login_scenario, f"{base_url}/demo/v1/login")
    assert run.status == "pass", run.error
    assert [step.status for step in run.steps] == ["pass"] * 4
    assert run.final_url.split("?")[0].endswith("/demo/v1/welcome")


def test_mouse_user_still_signs_in_on_v2(settings, locator, login_scenario, base_url):
    with open_session(settings) as session:
        run = BrowserAgent(settings, locator).run(session.page, login_scenario, f"{base_url}/demo/v2/login")
    assert run.status == "pass", run.error
    assert run.steps[2].element.tag == "div"


def test_missing_element_stops_after_three_attempts(settings, locator, base_url):
    scenario = Scenario(name="broken", steps=[Step(action="click", target="Create account button"), Step(action="expect_text", value="Done")])
    frames = []
    with open_session(settings) as session:
        agent = BrowserAgent(settings, locator, frame_sink=lambda label, png, meta: frames.append(label))
        run = agent.run(session.page, scenario, f"{base_url}/demo/v1/login")
    assert run.status == "fail"
    assert run.steps[0].attempts == 3
    assert "not found" in run.steps[0].error
    assert run.steps[1].status == "skipped"
    assert frames == ["mouse-fail-step-1"]
