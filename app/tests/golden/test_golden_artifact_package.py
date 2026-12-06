from __future__ import annotations

import json
from pathlib import Path

from getinfo.dossiers.golden_artifact_package import render_golden_artifact_package


ROOT = Path(__file__).resolve().parents[2]


def test_golden_artifact_package_renders_four_semantically_identical_views(tmp_path: Path) -> None:
    manifest = json.loads(
        (ROOT / "tests" / "fixtures" / "golden" / "kernel_design_autoresearch.complete.json").read_text(
            encoding="utf-8"
        )
    )

    package = render_golden_artifact_package(manifest, output_dir=tmp_path)

    assert package["status"] == "pass"
    assert set(package["views"]) == {"dashboard", "html", "markdown", "studyos"}
    assert len({item["semantic_hash"] for item in package["views"].values()}) == 1
    assert all(Path(item["path"]).is_file() for item in package["views"].values())

    markdown = Path(package["views"]["markdown"]["path"]).read_text(encoding="utf-8")
    html = Path(package["views"]["html"]["path"]).read_text(encoding="utf-8")
    studyos = Path(package["views"]["studyos"]["path"]).read_text(encoding="utf-8")
    dashboard = json.loads(Path(package["views"]["dashboard"]["path"]).read_text(encoding="utf-8"))

    assert "Kernel Design Autoresearch" in markdown
    assert "## Research Questions" in markdown
    assert "## Falsifiable Hypotheses" in markdown
    assert "No reduction in false promotion rate." in markdown
    assert "document grounding yield" in markdown
    assert "no reproducible gain across two domains" in markdown
    assert "getinfo-semantic-projection" in html
    assert studyos.startswith("---\n")
    assert dashboard["getinfo_semantic_projection"] == package["semantic_projection"]
    assert package["semantic_projection"]["experiments"][0]["metric"] == {
        "name": "document grounding yield",
        "value": 0.74,
    }
    assert package["semantic_projection"]["forecasts"][0][
        "disconfirming_conditions"
    ] == ["no reproducible gain across two domains"]
    assert dashboard["reader_semantics"] == package["semantic_projection"]


def test_artifact_projection_is_derived_from_dossier_content_not_caller_input(tmp_path: Path) -> None:
    manifest = json.loads(
        (ROOT / "tests" / "fixtures" / "golden" / "kernel_design_autoresearch.complete.json").read_text(
            encoding="utf-8"
        )
    )
    manifest["semantic_projection"] = {"claims": ["forged"]}

    package = render_golden_artifact_package(manifest, output_dir=tmp_path)

    assert package["semantic_projection"].get("claims") != ["forged"]
    assert package["semantic_projection"]["evidence_ids"] == [
        "ev_repo",
        "ev_paper",
        "ev_author",
        "ev_independent",
    ]
