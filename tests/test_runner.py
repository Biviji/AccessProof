from accessproof.runner import Runner, file_issue, list_results, load_result


def test_demo_flow_v1_then_v2(settings, login_scenario, base_url):
    runner = Runner(settings)
    first = runner.run(login_scenario, f"{base_url}/demo/v1/login")
    assert first.verdict == "PASS", first.summary
    assert first.baseline_action == "saved_first"
    assert first.finding is None
    assert set(first.evidence.videos) == {"mouse", "keyboard"}

    second = runner.run(login_scenario, f"{base_url}/demo/v2/login")
    assert second.verdict == "FAIL"
    assert second.baseline_action == "compared"
    assert second.mouse.status == "pass" and second.keyboard.status == "fail"
    assert second.regression.status == "fail"
    assert second.evidence.failure_screenshot == "failure.png"
    assert second.evidence.gif == "keyboard-focus.gif"
    assert second.finding.title_hint == '[A11y] "Sign in" button is not reachable with the keyboard'
    assert any("Press Tab 3 times" in step and '"unnamed button"' in step for step in second.finding.steps_to_reproduce)
    assert second.finding.element_html == '<div class="btn" id="submit">Sign in</div>'
    assert "<button type=\"submit\" class=\"btn\">Sign in</button>" in second.finding.suggested_fix

    stored = load_result(settings, second.id)
    assert stored is not None and stored.verdict == "FAIL"
    assert [r.id for r in list_results(settings)] == [second.id, first.id]

    issue = file_issue(settings, stored)
    assert issue.dry_run and not issue.created
    assert issue.draft.labels == ["bug", "accessibility", "priority-high"]
    assert f"/artifacts/{second.id}/keyboard-focus.gif" in issue.draft.body
    assert load_result(settings, second.id).issue is not None


def test_save_mode_overwrites_baseline(settings, login_scenario, base_url):
    result = Runner(settings).run(login_scenario, f"{base_url}/demo/v2/login", baseline_mode="save")
    assert result.baseline_action == "saved"
    assert result.verdict == "FAIL"
    compared = Runner(settings).run(login_scenario, f"{base_url}/demo/v2/login", baseline_mode="compare")
    assert compared.regression.regressions == []
