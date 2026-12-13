from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import BrowserContext, Page, sync_playwright

from accessproof.config import Settings


@dataclass
class Session:
    context: BrowserContext
    page: Page
    video_path: Path | None = None


@contextmanager
def open_session(
    settings: Settings,
    video_dir: Path | None = None,
    on_page: Callable[[Page], None] | None = None,
) -> Iterator[Session]:
    width, height = settings.viewport
    options: dict = {"viewport": {"width": width, "height": height}}
    if video_dir is not None:
        video_dir.mkdir(parents=True, exist_ok=True)
        options["record_video_dir"] = str(video_dir)
        options["record_video_size"] = {"width": width, "height": height}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=settings.headless)
        context = browser.new_context(**options)
        context.set_default_timeout(settings.action_timeout_ms)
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
            browser.close()
