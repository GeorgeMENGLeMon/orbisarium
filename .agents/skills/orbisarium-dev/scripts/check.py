"""Inspect the current checkout and optionally run the offline development slice."""
import argparse
import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[4]
APP = ROOT / "app"
WEB = APP / "webui"
WORK = APP / "output/workbench-dev-venv/bin/python"
SDK = APP / "output/research-agent-sdk-venv/bin/python"
WORK_TESTS = [
    "tests/test_stream_tools.py",
    "tests/investigation/test_evidence_gain.py",
    "tests/test_research_tools.py",
    "tests/test_agent_runtime.py::test_openai_agents_api_runtime_protocol_and_cleanup",
    "tests/test_agent_runtime.py::test_agent_tools_kernel_scoring_entity_graph_multimodel_and_revision_demo",
    "tests/test_agent_runtime.py::test_uncertain_session_creation_is_not_replayed_and_locks_portable_budget",
    "tests/test_workspace_reading_stream.py::test_private_items_hard_blocked_from_external_model_but_searchable_offline",
    "tests/test_workspace_reading_stream.py::test_readonly_projection_never_mutates_source_db_and_enforces_409",
]


def inventory():
    packages = json.loads((WEB / "package.json").read_text(encoding="utf8"))
    print("Node requirement", packages["engines"]["node"])
    for name in ("react", "vite", "vitest", "@playwright/test"):
        path = WEB / "node_modules" / name / "package.json"
        version = json.loads(path.read_text(encoding="utf8"))["version"] if path.is_file() else "missing"
        expected = (packages["dependencies"] | packages["devDependencies"])[name]
        print(f"{name} declared={expected} installed={version}")
    for path in (APP / ".venv/bin/python", WORK, SDK):
        print(path.relative_to(ROOT), "present" if path.is_file() else "missing")

    source = APP / "src/getinfo/workbench/agent_tools.py"
    tree = ast.parse(source.read_text(encoding="utf8"))
    names = [arg.value.value for call in ast.walk(tree) if isinstance(call, ast.Call)
             and isinstance(call.func, ast.Name) and call.func.id == "ToolSpec"
             for arg in call.keywords if arg.arg == "name" and isinstance(arg.value, ast.Constant)]
    print("Static ToolSpec declarations (not grants)", names)
    data = json.loads((APP / "docs/research/observatory/local-public-snapshot.json").read_text(encoding="utf8"))
    rows = data["publicItems"]
    if not rows or any(r.get("privacyScope") != "public" for r in rows):
        raise ValueError("Expected a non-empty public-only fixture")
    print("Public metadata", len(rows), "distinct versions", len({r["versionId"] for r in rows}))
    for field in ("publishedAt", "sourceId", "contentSha256"):
        print(field, "missing", sum(not r.get(field) for r in rows))


def tests():
    npm = shutil.which("npm")
    if not (WORK.is_file() and SDK.is_file() and npm and (WEB / "node_modules/.bin/vitest").is_file()):
        sys.exit("Missing test prerequisites. See references/development.md.")
    env = dict(os.environ, OPENAI_AGENTS_DISABLE_TRACING="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    for key in ("OPENAI_API_KEY", "ORBISARIUM_AGENT_ID", "PYTHONPATH", "PYTEST_ADDOPTS"):
        env.pop(key, None)
    flags = ["-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", "--tb=short"]
    suites = [
        (APP, [WORK, *flags, *WORK_TESTS]),
        (APP, [SDK, *flags, "tests/test_research_agent_sdk.py"]),
        (WEB, [npm, "test", "--", "src/features/reading-stream/ArrivalList.test.tsx",
               "src/features/reading-stream/EntityGraphCanvas.test.tsx"]),
    ]
    for cwd, command in suites:
        result = subprocess.run(command, cwd=cwd, env=env)
        if result.returncode:
            sys.exit(result.returncode)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", help="run the selected offline pytest and Vitest suites")
    args = parser.parse_args()
    inventory()
    if args.test:
        sys.stdout.flush()
        tests()
