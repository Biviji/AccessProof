from __future__ import annotations

import io
import shutil
from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import ConsoleMessage, Page, Request, Response
from pydantic import BaseModel, Field

from accessproof.browser_agent import FrameSink

GREEN = (46, 204, 113)
RED = (231, 76, 60)
GIF_WIDTH = 800


class Frame(BaseModel):
    mode: str
    label: str
    path: str
    meta: dict = Field(default_factory=dict)


class ConsoleEntry(BaseModel):
    mode: str
    type: str
    text: str
    location: str = ""


class NetworkEntry(BaseModel):
    mode: str
    method: str
    url: str
    status: int | None = None
    resource: str = ""
    failure: str = ""


class Evidence(BaseModel):
    run_dir: str
    frames: list[Frame] = Field(default_factory=list)
    videos: dict[str, str] = Field(default_factory=dict)
    gif: str | None = None
    failure_screenshot: str | None = None
    failure_caption: str = ""
    console: list[ConsoleEntry] = Field(default_factory=list)
    network: list[NetworkEntry] = Field(default_factory=list)

    def files(self) -> list[str]:
        items = [self.gif, self.failure_screenshot, *self.videos.values()]
        return [item for item in items if item]


def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype("arial.ttf", size)
    except OSError:
        return ImageFont.load_default(size=size)


def _dashed_rect(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], color, width: int = 4, dash: int = 10) -> None:
    x0, y0, x1, y1 = box
    for start in range(x0, x1, dash * 2):
        end = min(start + dash, x1)
        draw.line([(start, y0), (end, y0)], fill=color, width=width)
        draw.line([(start, y1), (end, y1)], fill=color, width=width)
    for start in range(y0, y1, dash * 2):
        end = min(start + dash, y1)
        draw.line([(x0, start), (x0, end)], fill=color, width=width)
        draw.line([(x1, start), (x1, end)], fill=color, width=width)


def _box(bbox, pad: int = 6) -> tuple[int, int, int, int] | None:
    if not bbox:
        return None
    x, y, w, h = bbox
    if w <= 0 or h <= 0:
        return None
    return int(x - pad), int(y - pad), int(x + w + pad), int(y + h + pad)


def annotate(png: bytes, focused=None, target=None, caption: str = "", missed: bool = False) -> Image.Image:
    image = Image.open(io.BytesIO(png)).convert("RGB")
    draw = ImageDraw.Draw(image, "RGBA")
    target_box = _box(target, pad=10)
    focused_box = _box(focused)
    if target_box and missed:
        _dashed_rect(draw, target_box, RED)
    elif target_box and focused_box != _box(target):
        _dashed_rect(draw, target_box, RED + (150,), width=2)
    if focused_box:
        draw.rectangle(focused_box, outline=GREEN, width=4)
    if caption:
        font = _font(22)
        height = 44
        draw.rectangle([0, image.height - height, image.width, image.height], fill=(0, 0, 0, 190))
        draw.text((16, image.height - height + 10), caption, fill=RED if missed else (255, 255, 255), font=font)
    return image


class EvidenceRecorder:
    def __init__(self, run_dir: Path):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.evidence = Evidence(run_dir=str(self.run_dir))
        self._raw: dict[str, bytes] = {}

    def rel(self, path: Path) -> str:
        return path.relative_to(self.run_dir).as_posix()

    def sink(self, mode: str) -> FrameSink:
        def save(label: str, png: bytes, meta: dict) -> None:
            path = self.run_dir / "frames" / mode / f"{label}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(png)
            self._raw[f"{mode}/{label}"] = png
            self.evidence.frames.append(Frame(mode=mode, label=label, path=self.rel(path), meta=meta))
        return save

    def attach(self, mode: str) -> Callable[[Page], None]:
        def hook(page: Page) -> None:
            def on_console(message: ConsoleMessage) -> None:
                location = message.location or {}
                where = f"{location.get('url', '')}:{location.get('lineNumber', '')}" if location.get("url") else ""
                self.evidence.console.append(ConsoleEntry(mode=mode, type=message.type, text=message.text, location=where))

            def on_page_error(error) -> None:
                self.evidence.console.append(ConsoleEntry(mode=mode, type="pageerror", text=str(error)))

            def on_response(response: Response) -> None:
                request = response.request
                if request.url.startswith("data:") or request.url.endswith("/favicon.ico"):
                    return
                self.evidence.network.append(NetworkEntry(
                    mode=mode, method=request.method, url=request.url, status=response.status, resource=request.resource_type,
                ))

            def on_failed(request: Request) -> None:
                if request.url.endswith("/favicon.ico"):
                    return
                self.evidence.network.append(NetworkEntry(
                    mode=mode, method=request.method, url=request.url, resource=request.resource_type, failure=request.failure or "failed",
                ))

            page.on("console", on_console)
            page.on("pageerror", on_page_error)
            page.on("response", on_response)
            page.on("requestfailed", on_failed)
        return hook

    def add_video(self, mode: str, path: Path | None) -> None:
        if path is None or not Path(path).exists():
            return
        target = self.run_dir / "videos" / f"{mode}.webm"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), target)
        self.evidence.videos[mode] = self.rel(target)

    def frames_for(self, mode: str) -> list[Frame]:
        return [frame for frame in self.evidence.frames if frame.mode == mode]

    def build_gif(self, mode: str = "keyboard", missed_press: int | None = None) -> str | None:
        frames = [f for f in self.frames_for(mode) if f.meta.get("kind") in {"start", "tab", "failure"}]
        if len(frames) < 2:
            return None
        images = []
        durations = []
        for frame in frames:
            meta = frame.meta
            missed = meta.get("kind") == "failure" or (missed_press is not None and meta.get("press") == missed_press)
            caption = meta.get("caption", "")
            if missed and meta.get("kind") == "tab":
                caption = f"{caption}  (skipped the target)"
            image = annotate(self._raw[f"{mode}/{frame.label}"], meta.get("focused"), meta.get("target"), caption, missed)
            ratio = GIF_WIDTH / image.width
            images.append(image.resize((GIF_WIDTH, int(image.height * ratio))).convert("P", palette=Image.Palette.ADAPTIVE, colors=128))
            durations.append(2200 if missed else 900)
        durations[-1] = max(durations[-1], 2500)
        path = self.run_dir / f"{mode}-focus.gif"
        images[0].save(path, save_all=True, append_images=images[1:], duration=durations, loop=0, optimize=True)
        self.evidence.gif = self.rel(path)
        return self.evidence.gif

    def failure_screenshot(self, mode: str, press: int | None, target, focused, caption: str) -> str | None:
        frames = self.frames_for(mode)
        chosen = None
        if press is not None:
            chosen = next((f for f in frames if f.meta.get("kind") == "tab" and f.meta.get("press") == press), None)
        if chosen is None:
            chosen = next((f for f in reversed(frames) if f.meta.get("kind") == "failure"), None)
        if chosen is None:
            return None
        image = annotate(self._raw[f"{mode}/{chosen.label}"], focused, target, caption, missed=True)
        path = self.run_dir / "failure.png"
        image.save(path)
        self.evidence.failure_screenshot = self.rel(path)
        self.evidence.failure_caption = caption
        return self.evidence.failure_screenshot
