from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def clone_workspace(source: Path, destination: Path) -> dict:
    """Online SQLite copy plus only referenced, hash-verified document objects.

    This is local rollback/restore evidence, never off-host deletion authorization.
    A failed destination is retained for inspection and must not be reused.
    """
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination or destination.is_relative_to(source) or source.is_relative_to(destination):
        raise ValueError("Source and destination overlap")
    if destination.exists():
        raise FileExistsError("Fresh restore destination required")
    database = source / "data/runtime.sqlite"
    if not database.is_file():
        raise FileNotFoundError("Source Workbench database unavailable")
    before = sha256(database)
    destination.mkdir(parents=True, mode=0o700)
    (destination / "data").mkdir(mode=0o700)
    copied_db = destination / "data/runtime.sqlite"
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as original:
        with sqlite3.connect(copied_db) as restored:
            original.backup(restored)
    copied_db.chmod(0o600)
    objects = {}
    with sqlite3.connect(copied_db) as restored:
        integrity = restored.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok" or restored.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Restored database integrity failed")
        for table, column in (("source_document_versions_v2", "content_sha256"),
                              ("source_document_representations_v2", "representation_sha256")):
            for relative, expected in restored.execute(f"SELECT object_path,{column} FROM {table}"):
                if relative in objects and objects[relative] != expected:
                    raise ValueError("Conflicting object hashes")
                objects[relative] = expected
    origin_root = (source / "data/source-objects").resolve()
    restored_root = destination / "data/source-objects"
    for relative, expected in objects.items():
        original = origin_root / relative
        if Path(relative).is_absolute() or ".." in Path(relative).parts or original.is_symlink() or not original.resolve().is_relative_to(origin_root):
            raise ValueError("Unsafe object path")
        if sha256(original) != expected:
            raise ValueError("Original object hash mismatch")
        target = restored_root / relative
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copyfile(original, target)
        target.chmod(0o600)
        if sha256(target) != expected:
            raise ValueError("Restored object hash mismatch")
    receipt = {"integrity": integrity, "verifiedObjects": len(objects),
               "sourceDatabaseHash": before, "restoredDatabaseHash": sha256(copied_db),
               "sourceDatabaseUnchanged": before == sha256(database),
               "independentRetentionProof": False, "credentialFilesCopied": False}
    receipt_path = destination / "restore-receipt.json"
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    receipt_path.chmod(0o600)
    return receipt
