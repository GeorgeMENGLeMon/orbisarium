"""Collector V2 + Clean 4-Layer SQLite Schema (WAL + CAS + FTS5).

Strictly writes only into the independent overlay directory (`$OVERLAY_ROOT/orbisarium_v2.sqlite`
and `$OVERLAY_ROOT/blobs/sha256/...`), keeping any mounted personal archive (D1) byte-for-byte
read-only. Zero background timers; zero anti-bot bypasses; private clips hard-enforced as
`privacy_scope='private'`.
"""
from getinfo.collector_v2.schema import SCHEMA_VERSION, init_v2_db
from getinfo.collector_v2.store import CollectorV2Store, VersionConflictError

__all__ = [
    "CollectorV2Store",
    "SCHEMA_VERSION",
    "VersionConflictError",
    "init_v2_db",
]
