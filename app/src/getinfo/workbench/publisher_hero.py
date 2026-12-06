"""The one publisher cover reviewed for the offline reading-stream edition."""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import stat
from urllib.parse import urljoin

from bs4 import BeautifulSoup


ARTICLE_URL = "https://developers.openai.com/blog/production-monitoring-with-codex"
HERO_URL = "https://developers.openai.com/images/blog/production-monitoring-with-codex/cover.webp"
# Original HTTPS response, not a thumbnail, re-encoding or locally generated image.
HERO_SHA256 = "c4e373a33257f5f5368eac5be976030be9370e7ae304dfa9e614ff7e59d3c8c8"
LOCAL_HERO = Path("originals/openai-cover.webp")
SIZE = (2048, 768)


def declared_hero(raw: bytes) -> dict:
    page = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    canonical = [t.get("href") for t in page.select("link[rel=canonical]")]
    social = [t.get("content") for t in page.select('meta[property="og:image"]')]
    heroes = [img for img in page.select("main picture img[src]")
              if urljoin(ARTICLE_URL, img["src"]) == HERO_URL]
    if canonical != [ARTICLE_URL] or social != [HERO_URL] or len(heroes) != 1:
        raise ValueError("OpenAI canonical, og:image and body hero must agree with the reviewed original")
    img = heroes[0]
    if (img.get("width"), img.get("height")) != tuple(map(str, SIZE)) or not img.get("alt"):
        raise ValueError("Publisher hero dimensions or alt are missing or changed")
    return dict(heroAlt=img["alt"], width=SIZE[0], height=SIZE[1])


def check_bytes(data: bytes):
    if sha256(data).hexdigest() != HERO_SHA256:
        raise ValueError("Publisher hero differs from the reviewed OpenAI WebP")


def read_publisher_hero(root: Path) -> bytes | None:
    path = root / LOCAL_HERO
    if path.resolve() != path.absolute():
        raise ValueError("Publisher hero path is redirected")
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 5_000_000:
        raise ValueError("Not a bounded, private publisher file")
    data = path.read_bytes()
    check_bytes(data)
    return data


def _save(root, data):
    # Open exclusively: never replace an existing public capture with new content.
    fd = os.open(root / LOCAL_HERO, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)


def prepare_publisher_hero(root: Path, fetcher=None):
    declared_hero((root / "originals/openai.html").read_bytes())
    if read_publisher_hero(root) is not None:
        return
    if fetcher is None:
        raise ValueError("Publisher hero has not been captured for offline use")

    def reject_redirect(_):
        raise ValueError("Redirect not allowed for the reviewed publisher hero")

    response = fetcher(HERO_URL, redirect_policy=reject_redirect)
    if response.url != HERO_URL or response.content_type.split(";")[0].strip().lower() != "image/webp":
        raise ValueError("Unexpected publisher hero URL or HTTP media type")
    check_bytes(response.payload)
    # Optional media dependency is needed only for the explicit first capture.
    from PIL import Image

    with Image.open(BytesIO(response.payload), formats=["WEBP"]) as img:
        if img.size != SIZE or img.n_frames != 1 or any(k in img.info for k in ("exif", "xmp", "icc_profile")):
            raise ValueError("Not the reviewed static, metadata-free cover")
        img.load()
    _save(root, response.payload)


def copy_publisher_hero(source: Path, dest: Path):
    """Seed a public-copy preview without a fetch or access to either SQLite store."""
    data = read_publisher_hero(source)
    if data is not None:
        declared_hero((dest / "originals/openai.html").read_bytes())
        if read_publisher_hero(dest) is None:
            _save(dest, data)
