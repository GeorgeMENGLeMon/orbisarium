from __future__ import annotations

import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class ScreenshotResult:
    url: str
    storage_path: str
    width: int
    height: int
    ok: bool
    stderr_path: str | None
    error: str | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def find_chrome() -> str | None:
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


def _probe_png(path: Path) -> tuple[int, int]:
    try:
        from PIL import Image

        with Image.open(path) as image:
            return image.width, image.height
    except Exception:
        return 0, 0


def capture_chrome_screenshot(
    url: str,
    out_path: Path,
    *,
    width: int = 1200,
    height: int = 1600,
    timeout: float = 35,
    chrome_path: str | None = None,
) -> ScreenshotResult:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    chrome = chrome_path or find_chrome()
    stderr_path = out_path.with_suffix(".stderr.log")
    if not chrome:
        return ScreenshotResult(url, str(out_path), 0, 0, False, None, "Chrome executable not found")

    cmd = [
        chrome,
        "--headless=new",
        "--disable-gpu",
        "--disable-background-networking",
        "--disable-component-update",
        "--no-first-run",
        "--no-default-browser-check",
        f"--user-data-dir=/tmp/getinfo-chrome-{out_path.stem}",
        f"--window-size={width},{height}",
        f"--screenshot={out_path}",
        url,
    ]
    with stderr_path.open("wb") as stderr:
        process = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=stderr)
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()

    ok = out_path.exists() and out_path.stat().st_size > 0
    actual_width, actual_height = _probe_png(out_path) if ok else (0, 0)
    return ScreenshotResult(
        url=url,
        storage_path=str(out_path),
        width=actual_width,
        height=actual_height,
        ok=ok,
        stderr_path=str(stderr_path),
        error=None if ok else f"Chrome screenshot failed with exit code {process.returncode}",
    )
