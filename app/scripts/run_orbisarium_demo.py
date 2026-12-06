"""Backward-compatible wrapper for `orbi-run` (`getinfo.workbench.demo_launcher`)."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from getinfo.workbench.demo_launcher import SEED_ARTICLES, create_demo_app, main  # noqa: E402,F401

if __name__ == "__main__":
    raise SystemExit(main())
