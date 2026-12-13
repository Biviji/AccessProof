from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

from accessproof.config import Settings


@dataclass
class Session:
    context: BrowserContext
    page: Page
    video_path: Path | None = None


class Launcher:
    def __init__(self, browser: Browser, settings: Settings):
        self.browser = browser
        self.settings = settings

    @contextmanager
    def session(self, video_dir: Path | None = None, on_page: Callable[[Page], None] | None = None) -> Iterator[Session]:
        width, height = self.settings.viewport
        options: dict = {"no_viewport": True} if not self.settings.headless else {"viewport": {"width": width, "height": height}}
        if video_dir is not None:
            video_dir.mkdir(parents=True, exist_ok=True)
            options["record_video_dir"] = str(video_dir)
            options["record_video_size"] = {"width": width, "height": height}
        context = self.browser.new_context(**options)
        context.set_default_timeout(self.settings.action_timeout_ms)
        context.set_default_navigation_timeout(self.settings.navigation_timeout_ms)
        page = context.new_page()
        if on_page is not None:
            on_page(page)
        session = Session(context=context, page=page)
        try:
            yield session
        finally:
            video = page.video
            context.close()
            if video is not None:
                session.video_path = Path(video.path())


@contextmanager
def open_browser(settings: Settings) -> Iterator[Launcher]:
    with sync_playwright() as playwright:
        args = [] if settings.headless else ["--start-maximized"]
        browser = playwright.chromium.launch(headless=settings.headless, args=args)
        try:
            yield Launcher(browser, settings)
        finally:
            browser.close()


@contextmanager
def open_session(
    settings: Settings,
    video_dir: Path | None = None,
    on_page: Callable[[Page], None] | None = None,
) -> Iterator[Session]:
    with open_browser(settings) as launcher, launcher.session(video_dir, on_page) as session:
        yield session
