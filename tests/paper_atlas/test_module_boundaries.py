from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).parents[2] / "src" / "getinfo" / "paper_atlas"
APPROVED_PREEXISTING_LARGE_MODULES = {
    "authority.py",
    "identity_authority.py",
    "lineage.py",
    "method_anatomy.py",
    "models.py",
    "opportunities.py",
    "relations.py",
    "repository.py",
    "resolver.py",
}


def test_task4_focused_modules_respect_size_budget() -> None:
    builder_lines = (ROOT / "builder.py").read_text(encoding="utf-8").splitlines()
    assert len(builder_lines) <= 350
    checked = {
        path.name
        for path in ROOT.glob("*.py")
        if path.name not in APPROVED_PREEXISTING_LARGE_MODULES
    }
    assert {
        "build_coordinator.py",
        "build_finalizer.py",
        "build_identity.py",
        "build_loop.py",
        "duration_ledger.py",
        "investigation_coordinator.py",
        "operation_executor.py",
        "operation_interpretation.py",
        "projection_records.py",
        "projection_validation.py",
        "semantic_validation.py",
    } <= checked
    for name in sorted(checked):
        lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
        assert len(lines) <= 600, name
