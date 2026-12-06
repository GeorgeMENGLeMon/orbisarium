from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


DEFAULT_STATEMENT = "这是我拥有版权或已获授权的文本，可用于我的私人 brief 与研究工作流。"
DEFAULT_LABEL = "page_avail"
DEFAULT_PREFIXES = ("original", "source", "raw", "content")
MARKDOWN_EXTENSIONS = {".md", ".markdown", ".mdx"}


@dataclass(frozen=True)
class UpdateResult:
    path: Path
    changed: bool


def is_markdown(path: Path) -> bool:
    return path.suffix.lower() in MARKDOWN_EXTENSIONS


def default_candidate(path: Path) -> bool:
    lower_name = path.name.lower()
    return is_markdown(path) and any(lower_name.startswith(prefix) for prefix in DEFAULT_PREFIXES)


def iter_targets(path: Path, *, recursive: bool = False, include_all_markdown: bool = False) -> Iterable[Path]:
    if path.is_file():
        yield path
        return

    walker = path.rglob if recursive else path.glob
    for candidate in walker("*"):
        if not candidate.is_file():
            continue
        if include_all_markdown:
            if is_markdown(candidate):
                yield candidate
            continue
        if default_candidate(candidate):
            yield candidate


def build_notice(statement: str, label: str) -> str:
    return f"> [{label}] {statement}"


def split_frontmatter(text: str) -> tuple[str, str]:
    if not text.startswith("---\n"):
        return "", text
    end = text.find("\n---\n", 4)
    if end == -1:
        return "", text
    frontmatter_end = end + len("\n---\n")
    return text[:frontmatter_end], text[frontmatter_end:]


def insert_notice(text: str, *, statement: str, label: str) -> tuple[str, bool]:
    notice = build_notice(statement, label)
    if notice in text:
        return text, False

    frontmatter, body = split_frontmatter(text)
    body = body.lstrip("\n")
    updated_body = f"{notice}\n\n{body}" if body else f"{notice}\n"
    if frontmatter:
        return f"{frontmatter}\n{updated_body}", True
    return updated_body, True


def apply_notice(path: Path, *, statement: str = DEFAULT_STATEMENT, label: str = DEFAULT_LABEL) -> UpdateResult:
    original = path.read_text(encoding="utf-8")
    updated, changed = insert_notice(original, statement=statement, label=label)
    if changed:
        path.write_text(updated, encoding="utf-8")
    return UpdateResult(path=path, changed=changed)
