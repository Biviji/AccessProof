from accessproof.a11y_tree import AccessibilityAnalyzer, AxeViolation, ViolationNode, name_hint, template_fixes
from accessproof.browser import open_session
from accessproof.llm import LLM


def _analyze(settings, url):
    with open_session(settings) as session:
        session.page.goto(url)
        return AccessibilityAnalyzer(LLM(settings)).analyze(session.page)


def test_v1_tree_has_semantic_sign_in_button(settings, base_url):
    report = _analyze(settings, f"{base_url}/demo/v1/login")
    keys = {node.key for node in report.interactive}
    assert {"textbox:email", "textbox:password", "button:show password", "button:sign in"} <= keys
    assert not [v for v in report.violations if v.impact in {"critical", "serious"}]


def test_v2_tree_loses_the_button_and_axe_flags_icon_button(settings, base_url):
    report = _analyze(settings, f"{base_url}/demo/v2/login")
    keys = {node.key for node in report.interactive}
    assert "button:sign in" not in keys
    assert any(node.role == "StaticText" and node.name == "Sign in" for node in report.nodes)
    assert "button-name" in {v.id for v in report.violations}
    fix = next(f for f in report.fixes if f.rule_id == "button-name")
    assert 'aria-label="Show password"' in fix.fix
    assert fix.method == "template"


def test_name_hint_reads_icon_classes():
    assert name_hint('<button class="btn icon-trash"></button>') == "Delete"
    assert name_hint("<button><svg></svg></button>") == "Describe the action"


def test_template_fix_for_unknown_rule_points_to_docs():
    violation = AxeViolation(id="new-rule", help="Something", help_url="https://example.test", nodes=[ViolationNode(target="#x")])
    assert template_fixes([violation])[0].fix == "See https://example.test"
