from __future__ import annotations

import os
import io
import json

import pytest

from getinfo.experiments import hotpotqa_umask_exec


class _ExecCalled(RuntimeError):
    pass


def test_umask_wrapper_sets_private_umask_before_exact_exec(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    umasks: list[int] = []
    executions: list[tuple[str, list[str], dict[str, str]]] = []

    monkeypatch.setattr(os, "umask", lambda value: umasks.append(value))

    def execvpe(executable: str, argv: list[str], env: dict[str, str]) -> None:
        executions.append((executable, argv, env))
        raise _ExecCalled

    monkeypatch.setattr(os, "execvpe", execvpe)
    monkeypatch.setenv("HOTPOQA_WRAPPER_TEST", "preserved")

    with pytest.raises(_ExecCalled):
        hotpotqa_umask_exec.main(
            ["--", "/usr/bin/python3", "-m", "worker", "predict"]
        )

    assert umasks == [0o077]
    assert executions == [
        (
            "/usr/bin/python3",
            ["/usr/bin/python3", "-m", "worker", "predict"],
            dict(os.environ),
        )
    ]


def test_umask_wrapper_loads_worker_environment_from_bounded_stdin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = json.dumps(
        {
            "schema_version": 1,
            "environment": {
                "PATH": "/usr/bin:/bin",
                "PYTHONPATH": "/opt/getinformation/code/src",
                "GETINFO_CPA_API_KEY": "ephemeral-capability",
            },
        }
    ) + "\n"
    monkeypatch.setattr(
        hotpotqa_umask_exec.sys,
        "stdin",
        io.TextIOWrapper(io.BytesIO(payload.encode("utf-8"))),
    )
    monkeypatch.setattr(os, "umask", lambda _value: None)
    observed: dict[str, object] = {}

    def execvpe(executable: str, argv: list[str], env: dict[str, str]) -> None:
        observed.update(executable=executable, argv=argv, env=env)
        raise _ExecCalled

    monkeypatch.setattr(os, "execvpe", execvpe)

    with pytest.raises(_ExecCalled):
        hotpotqa_umask_exec.main(
            ["--environment-stdin", "--", "/usr/bin/python3", "worker.py"]
        )

    assert observed == {
        "executable": "/usr/bin/python3",
        "argv": ["/usr/bin/python3", "worker.py"],
        "env": {
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": "/opt/getinformation/code/src",
            "GETINFO_CPA_API_KEY": "ephemeral-capability",
        },
    }


@pytest.mark.parametrize("argv", [[], ["--"], ["relative-worker"]])
def test_umask_wrapper_rejects_missing_or_relative_executable(argv: list[str]) -> None:
    with pytest.raises(ValueError, match="absolute executable"):
        hotpotqa_umask_exec.main(argv)
