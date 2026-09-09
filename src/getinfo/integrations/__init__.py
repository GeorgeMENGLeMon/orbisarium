"""Portable external-system handoff adapters."""

from getinfo.integrations.zotero import (
    ZoteroSyncRecord,
    export_dossier_papers_to_zotero,
)

__all__ = [
    "ZoteroSyncRecord",
    "export_dossier_papers_to_zotero",
]
