"""Build and check the offline course submission from the current working tree."""
import argparse
import hashlib
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

REPO = Path(__file__).resolve().parents[1]
TITLE = "Orbisarium：主动研究伙伴+蒙志侨"
REPORT = "Orbisarium团队项目报告"
PRINT_PDF = f"{REPORT}（打印终版）.pdf"
LAUNCHERS = ("orbi-run", "orbi-run.cmd", "启动 Orbisarium.command", "启动 Orbisarium.bat")
GUIDES = ("README.md", "安装与运行说明.md")
EXCLUDED = {
    ".git", ".venv", "node_modules", ".runtime", ".pytest_cache", "__pycache__",
    ".ds_store", "agents.md", "handoff.md", "swe-report", "auth.json",
}
PREBUILT = "app/src/getinfo/workbench/demo_webui/reading-stream.html"
LINK = re.compile(r"\[([^\]\n]+)\]\(([^\s)]+)\)")
PRODUCT_SPEC = "https://github.com/GeorgeMENGLeMon/orbisarium/blob/main/Orbisarium.md"


def excluded(path):
    parts = (part.casefold() for part in path.parts)
    return any(part in EXCLUDED or part.startswith(".env")
               or part.endswith((".pyc", ".db", ".sqlite", ".sqlite3", ".key", ".pem"))
               for part in parts)


def stage(root):
    executables = set()
    listing = subprocess.check_output(
        ["git", "ls-files", "--stage", "-z", "--", "app", "demo", *LAUNCHERS], cwd=REPO
    )
    for record in listing.decode("utf-8").split("\0"):
        if not record:
            continue
        metadata, name = record.split("\t", 1)
        path = Path(name)
        if excluded(path):
            continue
        mode, _, stage_number = metadata.split()
        source = REPO / path
        if mode not in {"100644", "100755"} or stage_number != "0" or source.is_symlink():
            raise ValueError(f"Unsupported source entry: {name}")
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        target.chmod(int(mode, 8) & 0o777)
        if mode == "100755":
            executables.add(path)

    for filename in GUIDES:
        shutil.copyfile(REPO / "submission/guides" / filename, root / filename)
    for ext in (".docx", ".pdf"):
        filename = REPORT + ext
        shutil.copyfile(REPO / "swe-report" / filename, root / filename)

    for filename in (*LAUNCHERS, PREBUILT, "demo/src/course_preview.py"):
        if not (root / filename).is_file():
            raise FileNotFoundError(filename)
    return executables


def adapt_links(root):
    # The source tree includes development notes with links to omitted repo files.
    # Keep bundled links relative and keep missing development targets as plain text.
    for document in root.rglob("*.md"):
        def resolve(match):
            label, target = match.groups()
            target = unquote(target.strip("<>"))
            if target.startswith(("#", "http://", "https://", "mailto:", "//", "data:")):
                return match[0]
            path, fragment, anchor = target.partition("#")
            if path.startswith("/Users/") and "/getinformation-codex/" in path:
                candidate = root / "app" / path.split("/getinformation-codex/", 1)[1]
            else:
                candidate = document.parent / path
            candidate = candidate.resolve()
            if candidate.is_relative_to(root) and candidate.exists():
                if not path.startswith("/"):
                    return match[0]
            elif candidate.name == REPORT + ".md":
                candidate = root / (REPORT + ".pdf")
                fragment = anchor = ""
            elif candidate.name == "Orbisarium.md":
                return f"[{label}]({PRODUCT_SPEC}{fragment}{anchor})"
            else:
                return label
            return f"[{label}]({Path(os.path.relpath(candidate, document.parent)).as_posix()}{fragment}{anchor})"

        original = document.read_text(encoding="utf-8")
        revised = LINK.sub(resolve, original)
        if revised != original:
            document.write_text(revised, encoding="utf-8")


def make_archive(root, archive, executables):
    with ZipFile(archive, "x") as bundle:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                name = path.relative_to(root.parent).as_posix()
                item = ZipInfo(name, date_time=(2026, 12, 6, 0, 0, 0))
                item.create_system = 3
                mode = 0o755 if path.relative_to(root) in executables else 0o644
                item.external_attr = (stat.S_IFREG | mode) << 16
                bundle.writestr(item, path.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)


def verify(root, archive):
    if archive.stat().st_size >= 50_000_000:
        raise ValueError("Attachment exceeds the 50 MB limit")
    names = set()
    with archive.open("rb") as raw, ZipFile(archive) as bundle:
        for entry in bundle.infolist():
            relative = Path(entry.filename)
            normalized = unicodedata.normalize("NFC", entry.filename).casefold()
            if (relative.parts[0] != TITLE or ".." in relative.parts or excluded(relative)
                    or re.search(r'[<>:"\\|?*]', entry.filename) or normalized in names):
                raise ValueError(f"Invalid or duplicate archive path: {relative}")
            names.add(normalized)
            raw.seek(entry.header_offset + 6)
            local_flags = struct.unpack("<H", raw.read(2))[0]
            if not local_flags & entry.flag_bits & 0x800:
                raise ValueError(f"Missing UTF-8 name flag: {relative}")
            if bundle.read(entry) != (root.parent / relative).read_bytes():
                raise ValueError(f"Archive differs from the staged file: {relative}")
        for launcher in ("orbi-run", "启动 Orbisarium.command"):
            mode = bundle.getinfo(f"{TITLE}/{launcher}").external_attr >> 16
            if mode & 0o111 != 0o111:
                raise ValueError(f"Missing launcher execute permission: {launcher}")
        for filename, separate in ((REPORT + ".pdf", PRINT_PDF), (REPORT + ".docx", REPORT + ".docx")):
            data = bundle.read(f"{TITLE}/{filename}")
            if data != (REPO / "swe-report" / filename).read_bytes():
                raise ValueError(f"Report differs from publication source: {filename}")
            (root.parent / separate).write_bytes(data)
            print(f"{separate}  SHA-256 {hashlib.sha256(data).hexdigest()}")
    print(f"{archive.name}  {archive.stat().st_size} bytes  {len(names)} files")
    print(f"SHA-256 {hashlib.sha256(archive.read_bytes()).hexdigest()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New or empty delivery directory")
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error("Choose a new or empty output directory")
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        root = Path(temp) / TITLE
        root.mkdir()
        executables = stage(root)
        adapt_links(root)
        archive = root.with_suffix(".zip")
        make_archive(root, archive, executables)
        verify(root, archive)
        for path in Path(temp).iterdir():
            path.rename(output / path.name)


if __name__ == "__main__":
    main()
