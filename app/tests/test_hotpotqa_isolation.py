from __future__ import annotations

import json
import stat
from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace

import pytest

import getinfo.experiments.hotpotqa_isolation as isolation_module
from getinfo.experiments.hotpotqa_isolation import (
    HotpotQAIsolationConfig,
    HotpotQAIsolationPaths,
    IsolationPolicyError,
    build_hotpotqa_isolation_policies,
    preflight_hotpotqa_isolation,
)


UMASK_WRAPPER = Path(isolation_module.__file__).with_name("hotpotqa_umask_exec.py")


def _passwd(name: str, uid: int, gid: int) -> SimpleNamespace:
    return SimpleNamespace(pw_name=name, pw_uid=uid, pw_gid=gid)


def _group(name: str, gid: int) -> SimpleNamespace:
    return SimpleNamespace(gr_name=name, gr_gid=gid)


def _node(kind: int, mode: int, uid: int, gid: int) -> SimpleNamespace:
    return SimpleNamespace(st_mode=kind | mode, st_uid=uid, st_gid=gid)


@pytest.fixture
def account_resolvers():
    users = {
        "getinfo-predict": _passwd("getinfo-predict", 2001, 2001),
        "getinfo-eval": _passwd("getinfo-eval", 2002, 2002),
    }
    groups = {
        "getinfo-predict": _group("getinfo-predict", 2001),
        "getinfo-eval": _group("getinfo-eval", 2002),
    }
    return users.__getitem__, groups.__getitem__


@pytest.fixture
def binary_resolver():
    binaries = {
        Path("/usr/bin/setpriv"): _node(stat.S_IFREG, 0o755, 0, 0),
        Path("/usr/bin/systemd-run"): _node(stat.S_IFREG, 0o755, 0, 0),
        Path("/usr/bin/unshare"): _node(stat.S_IFREG, 0o755, 0, 0),
        UMASK_WRAPPER: _node(stat.S_IFREG, 0o644, 0, 0),
    }
    return binaries.__getitem__


def _policies(account_resolvers, binary_resolver):
    passwd_resolver, group_resolver = account_resolvers
    return build_hotpotqa_isolation_policies(
        HotpotQAIsolationConfig(provider_gateway_url="http://127.0.0.1:8081/v1"),
        passwd_resolver=passwd_resolver,
        group_resolver=group_resolver,
        binary_resolver=binary_resolver,
    )


def test_production_policies_are_immutable_and_use_dedicated_defaults(
    account_resolvers,
    binary_resolver,
):
    policies = _policies(account_resolvers, binary_resolver)

    assert policies.prediction.user == "getinfo-predict"
    assert policies.prediction.group == "getinfo-predict"
    assert policies.evaluation.user == "getinfo-eval"
    assert policies.evaluation.group == "getinfo-eval"
    assert policies.prediction.network_mode == "loopback_gateway_only"
    assert policies.evaluation.network_mode == "isolated_no_loopback"
    with pytest.raises(FrozenInstanceError):
        policies.prediction.user = "root"


def test_prediction_argv_drops_groups_privileges_caps_and_sets_private_umask(
    account_resolvers,
    binary_resolver,
):
    policies = _policies(account_resolvers, binary_resolver)

    argv = policies.prediction.build_argv(("/usr/bin/python3", "worker.py", "--phase", "predict"))

    assert argv == (
        "/usr/bin/systemd-run",
        "--quiet",
        "--wait",
        "--pipe",
        "--collect",
        "--service-type=exec",
        "--property=IPAddressDeny=any",
        "--property=IPAddressAllow=localhost",
        "--property=NoNewPrivileges=yes",
        "--property=UMask=0077",
        "--",
        "/usr/bin/setpriv",
        "--reuid=2001",
        "--regid=2001",
        "--clear-groups",
        "--no-new-privs",
        "--inh-caps=-all",
        "--ambient-caps=-all",
        "--bounding-set=-all",
        "--reset-env",
        "--",
        "/usr/bin/python3",
        str(UMASK_WRAPPER),
        "--environment-stdin",
        "--",
        "/usr/bin/python3",
        "worker.py",
        "--phase",
        "predict",
    )
    assert all("sh -c" not in item for item in argv)
    assert policies.prediction.egress_enforcement == (
        "systemd_unit_ip_deny_any_allow_loopback"
    )


def test_evaluation_argv_enters_fresh_network_namespace_before_privilege_drop(
    account_resolvers,
    binary_resolver,
):
    policies = _policies(account_resolvers, binary_resolver)

    argv = policies.evaluation.build_argv(("/usr/bin/python3", "evaluate.py"))

    assert argv[:3] == ("/usr/bin/unshare", "--net", "--")
    assert argv[3:12] == (
        "/usr/bin/setpriv",
        "--reuid=2002",
        "--regid=2002",
        "--clear-groups",
        "--no-new-privs",
        "--inh-caps=-all",
        "--ambient-caps=-all",
        "--bounding-set=-all",
        "--reset-env",
    )
    assert argv[12:] == (
        "--",
            "/usr/bin/python3",
            str(UMASK_WRAPPER),
            "--environment-stdin",
            "--",
        "/usr/bin/python3",
        "evaluate.py",
    )
    assert policies.evaluation.loopback_available is False


def test_prediction_environment_keeps_only_safe_values_and_local_gateway(
    account_resolvers,
    binary_resolver,
):
    policies = _policies(account_resolvers, binary_resolver)

    env = policies.prediction.sanitize_environment(
        {
            "LANG": "zh_CN.UTF-8",
            "TZ": "Asia/Shanghai",
            "OPENAI_API_KEY": "upstream-secret",
            "CPA_API_KEY": "cpa-secret",
            "GETINFO_CPA_BASE_URL": "https://remote.invalid/v1",
            "AWS_SESSION_TOKEN": "token",
            "PYTHONPATH": "/tmp/injected",
        }
    )

    assert env == {
        "HOME": "/nonexistent",
        "LANG": "zh_CN.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PATH": "/usr/bin:/bin",
        "TZ": "Asia/Shanghai",
        "GETINFO_PROVIDER_GATEWAY_URL": "http://127.0.0.1:8081/v1",
    }
    assert not any("KEY" in name or "TOKEN" in name or "CPA" in name for name in env)


def test_worker_pythonpath_is_fixed_root_owned_and_cannot_be_injected(
    account_resolvers,
    binary_resolver,
):
    passwd_resolver, group_resolver = account_resolvers
    code_path = Path("/opt/getinformation/runtime/hotpotqa/code/abc/src")
    dependency_path = Path(
        "/opt/getinformation/runtime/hotpotqa/venv/lock/lib/python3.12/site-packages"
    )
    policies = build_hotpotqa_isolation_policies(
        HotpotQAIsolationConfig(
            provider_gateway_url="http://127.0.0.1:8081/v1",
            worker_pythonpath=(code_path, dependency_path),
        ),
        passwd_resolver=passwd_resolver,
        group_resolver=group_resolver,
        binary_resolver=binary_resolver,
        pythonpath_resolver=lambda _path: _node(stat.S_IFDIR, 0o755, 0, 0),
    )

    prediction = policies.prediction.sanitize_environment(
        {"PYTHONPATH": "/tmp/injected", "LANG": "C.UTF-8"}
    )
    evaluation = policies.evaluation.sanitize_environment(
        {"PYTHONPATH": "/tmp/injected", "LANG": "C.UTF-8"}
    )

    expected = f"{code_path}:{dependency_path}"
    assert prediction["PYTHONPATH"] == expected
    assert evaluation["PYTHONPATH"] == expected
    assert "/tmp/injected" not in prediction.values()
    assert policies.identity_payload()["prediction"]["worker_pythonpath"] == [
        str(code_path),
        str(dependency_path),
    ]


@pytest.mark.parametrize(
    ("metadata", "message"),
    (
        (_node(stat.S_IFLNK, 0o777, 0, 0), "symlink"),
        (_node(stat.S_IFDIR, 0o755, 501, 0), "root-owned"),
        (_node(stat.S_IFDIR, 0o775, 0, 0), "group/other writable"),
    ),
)
def test_worker_pythonpath_rejects_mutable_or_untrusted_directories(
    metadata,
    message,
    account_resolvers,
    binary_resolver,
):
    passwd_resolver, group_resolver = account_resolvers

    with pytest.raises(IsolationPolicyError, match=message):
        build_hotpotqa_isolation_policies(
            HotpotQAIsolationConfig(
                worker_pythonpath=(Path("/opt/getinformation/code/src"),),
            ),
            passwd_resolver=passwd_resolver,
            group_resolver=group_resolver,
            binary_resolver=binary_resolver,
            pythonpath_resolver=lambda _path: metadata,
        )


def test_prediction_invocation_injects_only_ephemeral_gateway_capability(
    account_resolvers,
    binary_resolver,
):
    policies = _policies(account_resolvers, binary_resolver)

    invocation = policies.prediction.build_invocation(
        ("/usr/bin/python3", "worker.py", "--phase", "predict"),
        source_environment={
            "LANG": "C.UTF-8",
            "CPA_API_KEY": "upstream-secret",
            "CPA_BASE_URL": "https://upstream.invalid/v1",
            "OPENAI_ACCESS_TOKEN": "must-not-leak",
        },
        gateway_capability_token="ephemeral-capability-1234567890",
    )

    assert "--reset-env" in invocation.argv
    assert invocation.argv[:2] == ("/usr/bin/systemd-run", "--quiet")
    worker_environment = json.loads(invocation.stdin_payload)["environment"]
    assert worker_environment["GETINFO_CPA_BASE_URL"] == "http://127.0.0.1:8081/v1"
    assert worker_environment["GETINFO_CPA_API_KEY"] == (
        "ephemeral-capability-1234567890"
    )
    assert "ephemeral-capability-1234567890" not in invocation.argv
    assert "ephemeral-capability-1234567890" not in invocation.environment.values()
    assert invocation.sensitive_values == ("ephemeral-capability-1234567890",)
    assert "upstream-secret" not in invocation.environment.values()
    assert "must-not-leak" not in invocation.environment.values()
    assert "https://upstream.invalid/v1" not in invocation.environment.values()


def test_evaluation_invocation_rejects_gateway_capability_and_has_no_credentials(
    account_resolvers,
    binary_resolver,
):
    policies = _policies(account_resolvers, binary_resolver)

    with pytest.raises(IsolationPolicyError, match="evaluation.*capability"):
        policies.evaluation.build_invocation(
            ("/usr/bin/python3", "evaluate.py"),
            source_environment={"CPA_API_KEY": "upstream-secret"},
            gateway_capability_token="ephemeral-capability-1234567890",
        )

    invocation = policies.evaluation.build_invocation(
        ("/usr/bin/python3", "evaluate.py"),
        source_environment={
            "LANG": "C.UTF-8",
            "CPA_API_KEY": "upstream-secret",
            "PYTHONPATH": "/tmp/injected",
        },
    )
    evaluation_environment = json.loads(invocation.stdin_payload)["environment"]
    assert evaluation_environment == {
        "HOME": "/nonexistent",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PATH": "/usr/bin:/bin",
    }
    assert invocation.sensitive_values == ()
    assert "--reset-env" in invocation.argv
    assert not any(
        marker in name.upper()
        for name in invocation.environment
        for marker in ("API_KEY", "TOKEN", "AUTH", "CREDENTIAL")
    )


def test_evaluation_environment_has_no_gateway_or_provider_credentials(
    account_resolvers,
    binary_resolver,
):
    policies = _policies(account_resolvers, binary_resolver)

    env = policies.evaluation.sanitize_environment(
        {
            "LANG": "C.UTF-8",
            "GETINFO_PROVIDER_GATEWAY_URL": "http://127.0.0.1:8081/v1",
            "ANTHROPIC_API_KEY": "secret",
            "AUTHORIZATION": "Bearer secret",
        }
    )

    assert env == {
        "HOME": "/nonexistent",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PATH": "/usr/bin:/bin",
    }


@pytest.mark.parametrize(
    "url",
    (
        "https://provider.example/v1",
        "http://localhost:8081/v1",
        "http://127.0.0.2:8081/v1",
        "http://user:pass@127.0.0.1:8081/v1",
    ),
)
def test_prediction_rejects_any_gateway_not_exactly_on_127_0_0_1(
    url,
    account_resolvers,
    binary_resolver,
):
    passwd_resolver, group_resolver = account_resolvers

    with pytest.raises(IsolationPolicyError, match="127.0.0.1"):
        build_hotpotqa_isolation_policies(
            HotpotQAIsolationConfig(provider_gateway_url=url),
            passwd_resolver=passwd_resolver,
            group_resolver=group_resolver,
            binary_resolver=binary_resolver,
        )


def test_root_execution_identity_is_rejected(account_resolvers, binary_resolver):
    _passwd_resolver, group_resolver = account_resolvers

    with pytest.raises(IsolationPolicyError, match="uid 0"):
        build_hotpotqa_isolation_policies(
            HotpotQAIsolationConfig(),
            passwd_resolver=lambda name: _passwd(name, 0, 2001),
            group_resolver=group_resolver,
            binary_resolver=binary_resolver,
        )


def test_prediction_and_evaluation_identity_collision_is_rejected(binary_resolver):
    with pytest.raises(IsolationPolicyError, match="distinct"):
        build_hotpotqa_isolation_policies(
            HotpotQAIsolationConfig(),
            passwd_resolver=lambda name: _passwd(name, 2001, 2001),
            group_resolver=lambda name: _group(name, 2001),
            binary_resolver=binary_resolver,
        )


def test_symlinked_production_binary_is_rejected(account_resolvers):
    passwd_resolver, group_resolver = account_resolvers

    def resolve_binary(path: Path):
        if path == Path("/usr/bin/setpriv"):
            return _node(stat.S_IFLNK, 0o777, 0, 0)
        return _node(stat.S_IFREG, 0o755, 0, 0)

    with pytest.raises(IsolationPolicyError, match="symlink"):
        build_hotpotqa_isolation_policies(
            HotpotQAIsolationConfig(),
            passwd_resolver=passwd_resolver,
            group_resolver=group_resolver,
            binary_resolver=resolve_binary,
        )


@pytest.mark.parametrize(
    ("metadata", "message"),
    (
        (_node(stat.S_IFREG, 0o755, 501, 0), "root-owned"),
        (_node(stat.S_IFREG, 0o644, 0, 0), "executable"),
        (_node(stat.S_IFREG, 0o775, 0, 0), "group/other writable"),
    ),
)
def test_untrusted_or_non_executable_production_binary_is_rejected(
    metadata,
    message,
    account_resolvers,
):
    passwd_resolver, group_resolver = account_resolvers

    with pytest.raises(IsolationPolicyError, match=message):
        build_hotpotqa_isolation_policies(
            HotpotQAIsolationConfig(),
            passwd_resolver=passwd_resolver,
            group_resolver=group_resolver,
            binary_resolver=lambda _path: metadata,
        )


def test_policy_identity_is_deterministic_and_binds_security_relevant_fields(
    account_resolvers,
    binary_resolver,
):
    first = _policies(account_resolvers, binary_resolver)
    second = _policies(account_resolvers, binary_resolver)

    assert first.identity_payload() == second.identity_payload()
    assert first.identity_sha256() == second.identity_sha256()
    assert len(first.identity_sha256()) == 64
    assert first.identity_payload()["prediction"]["provider_gateway_url"] == (
        "http://127.0.0.1:8081/v1"
    )
    assert first.identity_payload()["evaluation"]["loopback_available"] is False


def test_preflight_accepts_expected_access_matrix(account_resolvers, binary_resolver):
    policies = _policies(account_resolvers, binary_resolver)
    paths = HotpotQAIsolationPaths(
        secret_paths=(Path("/secrets/provider.env"),),
        evaluator_gold_path=Path("/gold/hotpotqa.jsonl"),
        prediction_inputs=(Path("/input/predict.jsonl"),),
        evaluation_inputs=(Path("/input/evaluate.jsonl"),),
        prediction_output_dir=Path("/output/predict"),
        evaluation_output_dir=Path("/output/evaluate"),
    )
    nodes = {
        Path("/secrets/provider.env"): _node(stat.S_IFREG, 0o600, 0, 0),
        Path("/gold/hotpotqa.jsonl"): _node(stat.S_IFREG, 0o400, 2002, 2002),
        Path("/input/predict.jsonl"): _node(stat.S_IFREG, 0o440, 0, 2001),
        Path("/input/evaluate.jsonl"): _node(stat.S_IFREG, 0o440, 0, 2002),
        Path("/output/predict"): _node(stat.S_IFDIR, 0o700, 2001, 2001),
        Path("/output/evaluate"): _node(stat.S_IFDIR, 0o700, 2002, 2002),
    }

    result = preflight_hotpotqa_isolation(policies, paths, stat_resolver=nodes.__getitem__)

    assert result.ok is True
    assert result.policy_sha256 == policies.identity_sha256()
    assert result.checked_paths == 6


def test_preflight_rejects_gold_readable_by_prediction(account_resolvers, binary_resolver):
    policies = _policies(account_resolvers, binary_resolver)
    paths = HotpotQAIsolationPaths(
        evaluator_gold_path=Path("/gold/hotpotqa.jsonl"),
        prediction_output_dir=Path("/output/predict"),
        evaluation_output_dir=Path("/output/evaluate"),
    )
    nodes = {
        Path("/gold/hotpotqa.jsonl"): _node(stat.S_IFREG, 0o444, 2002, 2002),
        Path("/output/predict"): _node(stat.S_IFDIR, 0o700, 2001, 2001),
        Path("/output/evaluate"): _node(stat.S_IFDIR, 0o700, 2002, 2002),
    }

    with pytest.raises(IsolationPolicyError, match="gold.*prediction"):
        preflight_hotpotqa_isolation(policies, paths, stat_resolver=nodes.__getitem__)


def test_preflight_rejects_secret_or_output_visible_to_wrong_identity(
    account_resolvers,
    binary_resolver,
):
    policies = _policies(account_resolvers, binary_resolver)
    paths = HotpotQAIsolationPaths(
        secret_paths=(Path("/secrets/provider.env"),),
        evaluator_gold_path=Path("/gold/hotpotqa.jsonl"),
        prediction_output_dir=Path("/output/predict"),
        evaluation_output_dir=Path("/output/evaluate"),
    )
    nodes = {
        Path("/secrets/provider.env"): _node(stat.S_IFREG, 0o644, 0, 0),
        Path("/gold/hotpotqa.jsonl"): _node(stat.S_IFREG, 0o400, 2002, 2002),
        Path("/output/predict"): _node(stat.S_IFDIR, 0o770, 2001, 2002),
        Path("/output/evaluate"): _node(stat.S_IFDIR, 0o700, 2002, 2002),
    }

    with pytest.raises(IsolationPolicyError, match="secret"):
        preflight_hotpotqa_isolation(policies, paths, stat_resolver=nodes.__getitem__)


def test_preflight_rejects_writable_input(account_resolvers, binary_resolver):
    policies = _policies(account_resolvers, binary_resolver)
    paths = HotpotQAIsolationPaths(
        evaluator_gold_path=Path("/gold/hotpotqa.jsonl"),
        prediction_inputs=(Path("/input/predict.jsonl"),),
        prediction_output_dir=Path("/output/predict"),
        evaluation_output_dir=Path("/output/evaluate"),
    )
    nodes = {
        Path("/gold/hotpotqa.jsonl"): _node(stat.S_IFREG, 0o400, 2002, 2002),
        Path("/input/predict.jsonl"): _node(stat.S_IFREG, 0o640, 2001, 2001),
        Path("/output/predict"): _node(stat.S_IFDIR, 0o700, 2001, 2001),
        Path("/output/evaluate"): _node(stat.S_IFDIR, 0o700, 2002, 2002),
    }

    with pytest.raises(IsolationPolicyError, match="input.*writable"):
        preflight_hotpotqa_isolation(policies, paths, stat_resolver=nodes.__getitem__)


def test_preflight_rejects_output_writable_by_other_identity(
    account_resolvers,
    binary_resolver,
):
    policies = _policies(account_resolvers, binary_resolver)
    paths = HotpotQAIsolationPaths(
        evaluator_gold_path=Path("/gold/hotpotqa.jsonl"),
        prediction_output_dir=Path("/output/predict"),
        evaluation_output_dir=Path("/output/evaluate"),
    )
    nodes = {
        Path("/gold/hotpotqa.jsonl"): _node(stat.S_IFREG, 0o400, 2002, 2002),
        Path("/output/predict"): _node(stat.S_IFDIR, 0o707, 2001, 2001),
        Path("/output/evaluate"): _node(stat.S_IFDIR, 0o700, 2002, 2002),
    }

    with pytest.raises(IsolationPolicyError, match="output must be private"):
        preflight_hotpotqa_isolation(policies, paths, stat_resolver=nodes.__getitem__)
