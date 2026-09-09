from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from pydantic import ValidationError

import getinfo.multimodal as multimodal
from getinfo.multimodal import GeneratedMediaReceipt
from getinfo.multimodal import clock_authority
from getinfo.multimodal import ChromiumCaptureBackend
from getinfo.multimodal.models import TerminalBudgetEvent
from tests.multimodal.test_task6_corrective_round10 import (
    _attempt_adversarial_publishable_history,
)
from tests.multimodal.test_task6_corrective_round12 import (
    _canonical_selection,
    _capture_html,
    _rehash_terminal_attack,
    _selection_boundary_receipt,
)
from tests.multimodal.test_task6_corrective_round2 import _generated_receipt


@pytest.mark.parametrize(
    "svg_fragment",
    [
        '<image href="__URI__" width="100" height="100"/>',
        (
            '<image xlink:href="__URI__" width="100" height="100" '
            'xmlns:xlink="http://www.w3.org/1999/xlink"/>'
        ),
        '<use href="__URI__#external-shape"/>',
        (
            '<defs><filter id="external-filter">'
            '<feImage href="__URI__"/></filter></defs>'
            '<rect width="100" height="100" filter="url(#external-filter)"/>'
        ),
    ],
)
def test_report_capture_rejects_external_svg_paint_resources(
    tmp_path: Path,
    svg_fragment: str,
) -> None:
    external = tmp_path / "external.svg"
    external.write_text(
        (
            '<svg xmlns="http://www.w3.org/2000/svg" '
            'width="100" height="100">'
            '<rect id="external-shape" width="100" height="100" fill="red"/>'
            "</svg>"
        ),
        encoding="utf-8",
    )
    content = f"""<!doctype html>
<html>
<body>
  <svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">
    {svg_fragment.replace("__URI__", external.as_uri())}
  </svg>
  <main style="height:1800px">Candidate bytes stay unchanged.</main>
</body>
</html>
"""

    with pytest.raises(
        ValueError,
        match="external resource|SVG resource|non-embedded",
    ):
        _capture_html(
            artifact_id="round-14-external-svg-report",
            content=content,
        )


def test_report_capture_rejects_external_svg_use_before_chromium_probe(
    tmp_path: Path,
) -> None:
    content = b"""<!doctype html>
<html>
<body>
  <svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">
    <use href="file:///outside-candidate.svg#external-shape"/>
  </svg>
</body>
</html>
"""
    backend = ChromiumCaptureBackend(
        executable=str(tmp_path / "missing-chromium")
    )

    with pytest.raises(
        ValueError,
        match="external resource|SVG resource|non-embedded",
    ):
        backend.capture_report_segments(
            content=content,
            media_type="text/html",
            width=1200,
            height=1600,
            use_cache=False,
        )


def test_direct_svg_capture_rejects_resource_bytes_outside_candidate(
    tmp_path: Path,
) -> None:
    external = tmp_path / "external.svg"
    external.write_text(
        (
            '<svg xmlns="http://www.w3.org/2000/svg" '
            'width="640" height="360">'
            '<rect width="640" height="360" fill="red"/>'
            "</svg>"
        ),
        encoding="utf-8",
    )
    candidate = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360">'
        f'<image href="{external.as_uri()}" width="640" height="360"/>'
        "</svg>"
    ).encode("utf-8")

    with pytest.raises(
        ValueError,
        match="external resource|SVG resource|non-embedded",
    ):
        ChromiumCaptureBackend().capture_exact(
            content=candidate,
            media_type="image/svg+xml",
            width=640,
            height=360,
            use_cache=False,
        )


def _fixed_shadow_overflow_html(marker: str) -> str:
    shadow_colors = {
        "ALPHA": "#ff0000",
        "BETA": "#00ff00",
        "OMEGA": "#0000ff",
    }
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    html, body {{ margin: 0; }}
    main {{ height: 3200px; background: white; }}
    .fixed-shadow {{
      position: fixed;
      top: 0;
      left: 0;
      width: 100px;
      height: 100px;
      background: white;
      box-shadow: 0 1700px 0 0 {shadow_colors[marker]};
    }}
  </style>
</head>
<body>
  <main>Canonical report body.</main>
  <div class="fixed-shadow"></div>
</body>
</html>
"""


def test_publishable_history_fails_closed_for_fixed_shadow_outside_viewports() -> None:
    with pytest.raises(
        ValueError,
        match="paint effect|box-shadow|capture coverage",
    ):
        _attempt_adversarial_publishable_history(
            _fixed_shadow_overflow_html
        )


@pytest.mark.parametrize(
    "paint_effect",
    [
        "filter:blur(8px)",
        "mask-image:linear-gradient(black, transparent)",
        "clip-path:circle(40%)",
        "text-shadow:1600px 0 0 red",
        "outline:12px solid red",
    ],
)
def test_report_capture_fails_closed_on_unbounded_paint_effects(
    paint_effect: str,
) -> None:
    content = f"""<!doctype html>
<html>
<body>
  <div style="position:fixed;top:0;left:0;{paint_effect}">
    Unbounded paint
  </div>
  <main style="height:1800px">Canonical body.</main>
</body>
</html>
"""

    with pytest.raises(
        ValueError,
        match="paint effect|capture coverage",
    ):
        _capture_html(
            artifact_id="round-14-unbounded-paint",
            content=content,
        )


def _fresh_process_receipt_replay(
    receipt_path: Path,
    *,
    signing_key: str,
    ledger_path: Path,
) -> subprocess.CompletedProcess[str]:
    root = Path(__file__).resolve().parents[2]
    env = {
        **os.environ,
        "GETINFO_MULTIMODAL_CLOCK_SIGNING_KEY": signing_key,
        "GETINFO_MULTIMODAL_CLOCK_LEDGER_PATH": str(ledger_path),
        "PYTHONPATH": str(root / "src"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    return subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys\n"
                "from pathlib import Path\n"
                "from getinfo.multimodal import GeneratedMediaReceipt\n"
                "receipt = GeneratedMediaReceipt.model_validate_json("
                "Path(sys.argv[1]).read_text(encoding='utf-8'))\n"
                "receipt.assert_publishable()\n"
                "print(receipt.status)\n"
            ),
            str(receipt_path),
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_genuine_receipt_replays_after_restart_only_with_deployment_key(
    tmp_path: Path,
) -> None:
    receipt = _generated_receipt()
    receipt_path = tmp_path / "genuine-receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    signing_key = os.environ["GETINFO_MULTIMODAL_CLOCK_SIGNING_KEY"]
    ledger_path = Path(
        os.environ["GETINFO_MULTIMODAL_CLOCK_LEDGER_PATH"]
    )

    same_key = _fresh_process_receipt_replay(
        receipt_path,
        signing_key=signing_key,
        ledger_path=ledger_path,
    )
    different_key = _fresh_process_receipt_replay(
        receipt_path,
        signing_key="ff" * 32,
        ledger_path=ledger_path,
    )

    assert same_key.returncode == 0, same_key.stderr
    assert same_key.stdout.strip() == "selected"
    assert different_key.returncode != 0
    assert "authority" in different_key.stderr.lower()


def test_tampered_durable_ledger_fails_closed_in_fresh_process(
    tmp_path: Path,
) -> None:
    receipt = _generated_receipt()
    receipt_path = tmp_path / "ledger-bound-receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    signing_key = os.environ["GETINFO_MULTIMODAL_CLOCK_SIGNING_KEY"]
    ledger_path = Path(
        os.environ["GETINFO_MULTIMODAL_CLOCK_LEDGER_PATH"]
    )
    genuine = _fresh_process_receipt_replay(
        receipt_path,
        signing_key=signing_key,
        ledger_path=ledger_path,
    )
    assert genuine.returncode == 0, genuine.stderr

    ledger = ledger_path.read_text(encoding="utf-8")
    assert '"record_type":"run_started"' in ledger
    tampered_ledger_path = tmp_path / "tampered-ledger.jsonl"
    tampered_ledger_path.write_text(
        ledger.replace(
            '"record_type":"run_started"',
            '"record_type":"run_forged_"',
            1,
        ),
        encoding="utf-8",
    )

    tampered = _fresh_process_receipt_replay(
        receipt_path,
        signing_key=signing_key,
        ledger_path=tampered_ledger_path,
    )
    assert tampered.returncode != 0
    assert "ledger" in tampered.stderr.lower()


def test_public_api_cannot_authenticate_rewritten_terminal_truth() -> None:
    assert "TerminalBudgetEvent" not in multimodal.__all__
    assert not hasattr(TerminalBudgetEvent, "authorized")
    assert not hasattr(clock_authority, "attest_terminal_event")

    receipt = _selection_boundary_receipt()
    assert receipt.status == "blocked_budget"
    selection = _canonical_selection(receipt)
    payload = json.loads(receipt.model_dump_json())
    payload["status"] = "selected"
    payload["selection"] = selection.model_dump(mode="json")
    payload["wall_time_seconds"] = 0.5
    payload["blockers"] = []
    payload["capability_receipts"] = [
        item
        for item in payload["capability_receipts"]
        if item["status"] != "exhausted"
    ]
    payload["terminal_budget_event"].update(
        {
            "phase": "selection",
            "request_sha256": None,
            "selection_sha256": selection.selection_sha256,
            "elapsed_seconds": 0.5,
        }
    )
    _rehash_terminal_attack(
        payload,
        attempted_selection_sha256=selection.selection_sha256,
    )

    with pytest.raises(
        (ValidationError, ValueError),
        match="authority|terminal.*event|clock|ledger",
    ):
        GeneratedMediaReceipt.model_validate_json(
            json.dumps(payload)
        ).assert_publishable()
