from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

from accessproof.config import Settings

HOLDER_HTML = """<!DOCTYPE html><html lang="en"><head><title>AccessProof</title><style>
body{margin:0;height:100vh;display:grid;place-items:center;font-family:'Segoe UI',system-ui,sans-serif;background:#f6f7f6;color:#17201b}
p{margin:0;font-size:18px}strong{display:block;font-size:28px;margin-bottom:8px}</style></head>
<body><p><strong>AccessProof</strong>The agent opens each step of the test in a new tab of this window.</p></body></html>"""

FRESH_STORAGE_JS = """(() => { try { if (!sessionStorage.getItem('__accessproof')) { localStorage.clear(); sessionStorage.setItem('__accessproof', '1'); } } catch (e) {} })()"""


@dataclass
class Session:
    context: BrowserContext
    page: Page
    video_path: Path | None = None


class Launcher:
    def __init__(self, browser: Browser, settings: Settings):
        self.browser = browser
        self.settings = settings
        self._window: BrowserContext | None = None
        self._video_tmp: Path | None = None

    def _configure(self, context: BrowserContext) -> None:
        context.set_default_timeout(self.settings.action_timeout_ms)
        context.set_default_navigation_timeout(self.settings.navigation_timeout_ms)

    def _shared_window(self) -> BrowserContext:
        if self._window is None:
            width, height = self.settings.viewport
            self._video_tmp = Path(tempfile.mkdtemp(prefix="accessproof-video-"))
            self._window = self.browser.new_context(
                no_viewport=True,
                record_video_dir=str(self._video_tmp),
                record_video_size={"width": width, "height": height},
            )
            self._configure(self._window)
            self._window.new_page().set_content(HOLDER_HTML)
        return self._window

    @contextmanager
    def session(self, video_dir: Path | None = None, on_page: Callable[[Page], None] | None = None) -> Iterator[Session]:
        if self.settings.headless:
            with self._isolated_session(video_dir, on_page) as session:
                yield session
        else:
            with self._tab_session(video_dir, on_page) as session:
                yield session

    @contextmanager
    def _isolated_session(self, video_dir: Path | None, on_page: Callable[[Page], None] | None) -> Iterator[Session]:
        width, height = self.settings.viewport
        options: dict = {"viewport": {"width": width, "height": height}}
        if video_dir is not None:
            video_dir.mkdir(parents=True, exist_ok=True)
            options["record_video_dir"] = str(video_dir)
            options["record_video_size"] = {"width": width, "height": height}
        context = self.browser.new_context(**options)
        self._configure(context)
        page = context.new_page()
        if on_page is not None:
            on_page(page)
        session = Session(context=context, page=page)
        try:
            yield session
        finally:
            video = page.video
            context.close()
            if video is not None and video_dir is not None:
                session.video_path = Path(video.path())

    @contextmanager
    def _tab_session(self, video_dir: Path | None, on_page: Callable[[Page], None] | None) -> Iterator[Session]:
        context = self._shared_window()
        context.clear_cookies()
        page = context.new_page()
        page.add_init_script(FRESH_STORAGE_JS)
        page.bring_to_front()
        if on_page is not None:
            on_page(page)
        session = Session(context=context, page=page)
        try:
            yield session
        finally:
            video = page.video
            page.close()
            if video is not None and video_dir is not None:
                video_dir.mkdir(parents=True, exist_ok=True)
                target = video_dir / "video.webm"
                video.save_as(target)
                session.video_path = target

    def close(self) -> None:
        if self._window is not None:
            self._window.close()
            self._window = None
        if self._video_tmp is not None:
            shutil.rmtree(self._video_tmp, ignore_errors=True)
            self._video_tmp = None


@contextmanager
def open_browser(settings: Settings) -> Iterator[Launcher]:
    with sync_playwright() as playwright:
        args = [] if settings.headless else ["--start-maximized"]
        browser = playwright.chromium.launch(headless=settings.headless, args=args)
        launcher = Launcher(browser, settings)
        try:
            yield launcher
        finally:
            launcher.close()
            browser.close()


@contextmanager
def open_session(
    settings: Settings,
    video_dir: Path | None = None,
    on_page: Callable[[Page], None] | None = None,
) -> Iterator[Session]:
    with open_browser(settings) as launcher, launcher.session(video_dir, on_page) as session:
        yield session
