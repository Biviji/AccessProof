from PIL import Image

from accessproof.browser import open_browser
from accessproof.evidence import EvidenceRecorder
from accessproof.keyboard import KeyboardNavigator


def test_records_frames_logs_video_gif_and_failure_shot(settings, locator, login_scenario, base_url, tmp_path):
    recorder = EvidenceRecorder(tmp_path / "run")
    with open_browser(settings) as launcher:
        with launcher.session(video_dir=tmp_path / "raw-video", on_page=recorder.attach("keyboard")) as session:
            run = KeyboardNavigator(settings, locator, frame_sink=recorder.sink("keyboard")).run(
                session.page, login_scenario, f"{base_url}/demo/v2/login"
            )
    recorder.add_video("keyboard", session.video_path)
    issue = next(i for i in run.issues if i.kind == "unreachable")
    recorder.build_gif("keyboard", missed_press=issue.press)
    recorder.failure_screenshot("keyboard", issue.press, issue.element.bbox, issue.actual_next.bbox, "Focus skipped Sign in")
    evidence = recorder.evidence

    labels = [frame.label for frame in evidence.frames]
    assert labels[0] == "keyboard-start"
    assert "keyboard-missed-step-3" in labels
    assert sum(1 for label in labels if label.startswith("keyboard-tab-")) == run.total_presses

    gif = Image.open(tmp_path / "run" / evidence.gif)
    assert gif.is_animated and gif.n_frames >= 5 and gif.width == 800
    shot = Image.open(tmp_path / "run" / evidence.failure_screenshot).convert("RGB")
    x, y, w, h = issue.element.bbox
    red = shot.getpixel((x - 6, y - 10))
    assert red[0] > 200 and red[1] < 120

    assert (tmp_path / "run" / evidence.videos["keyboard"]).stat().st_size > 0
    assert any(entry.url.endswith("/demo/v2/login") and entry.status == 200 for entry in evidence.network)
    assert evidence.files() == ["keyboard-focus.gif", "failure.png", "videos/keyboard.webm"]


def test_console_messages_are_captured(settings, base_url, tmp_path):
    recorder = EvidenceRecorder(tmp_path / "run")
    with open_browser(settings) as launcher, launcher.session(on_page=recorder.attach("mouse")) as session:
        session.page.goto(f"{base_url}/demo/v1/login")
        session.page.evaluate("signIn()")
        session.page.wait_for_timeout(100)
    assert any(e.type == "warning" and "missing fields" in e.text for e in recorder.evidence.console)
