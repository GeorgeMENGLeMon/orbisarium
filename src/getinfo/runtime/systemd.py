from __future__ import annotations

from pathlib import Path
from typing import Any

from getinfo.runtime.profile import RuntimeProfile


def _default_python_path(profile: RuntimeProfile) -> Path:
    return profile.paths["repo"] / ".venv" / "bin" / "python"


def _default_env_file(profile: RuntimeProfile) -> Path:
    return profile.paths["secrets"] / "env" / "getinformation.env"


def _quote_systemd_env_value(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{escaped}"'


def _safe_environment_lines(profile: RuntimeProfile) -> list[str]:
    return [
        f"Environment={key}={_quote_systemd_env_value(value)}"
        for key, value in sorted(profile.safe_env().items())
    ]


def _service_identity_lines(profile: RuntimeProfile) -> list[str]:
    lines: list[str] = []
    if profile.service_user:
        lines.append(f"User={profile.service_user}")
    if profile.service_group:
        lines.append(f"Group={profile.service_group}")
    return lines


def _rewrite_systemd_line(
    line: str,
    *,
    profile: RuntimeProfile,
    python_path: Path,
    env_file: Path,
) -> str:
    if line.startswith("WorkingDirectory="):
        return f"WorkingDirectory={profile.paths['repo']}"
    if line.startswith("EnvironmentFile="):
        raw = line.removeprefix("EnvironmentFile=")
        optional = raw.startswith("-")
        source_path = Path(raw.removeprefix("-"))
        if source_path.name == "storage-policy.env":
            target = profile.paths["repo"] / "config" / "storage-policy.env"
            return f"EnvironmentFile={'-' if optional else ''}{target}"
        return f"EnvironmentFile=-{env_file}"
    if line.startswith("Environment=PYTHONPATH="):
        return f"Environment=PYTHONPATH={profile.paths['repo'] / 'src'}"
    if line.startswith("ExecStart="):
        command = line.removeprefix("ExecStart=")
        if "python " in command:
            suffix = command.split("python ", 1)[1]
            return f"ExecStart={python_path} {suffix}"
    return line


def _install_commands(output_dir: Path, unit_names: list[str]) -> list[str]:
    timer_names = sorted(name for name in unit_names if name.endswith(".timer"))
    service_names = sorted(name for name in unit_names if name.endswith(".service"))
    commands = [
        f"sudo cp {output_dir}/*.service {output_dir}/*.timer /etc/systemd/system/",
        "sudo systemctl daemon-reload",
    ]
    if "getinfo-webui.service" in service_names:
        commands.append("sudo systemctl enable --now getinfo-webui.service")
    for timer in timer_names:
        commands.append(f"sudo systemctl enable --now {timer}")
    return commands


def render_systemd_units(
    profile: RuntimeProfile,
    *,
    source_dir: str | Path,
    output_dir: str | Path,
    python_path: str | Path | None = None,
    env_file: str | Path | None = None,
    require_systemd_capability: bool = True,
) -> dict[str, Any]:
    """Render portable systemd units from repo templates.

    The checked-in unit files are intentionally simple and may contain
    historical `/opt/getinformation` defaults. This renderer rewrites runtime
    paths from the selected `RuntimeProfile` so the same repo can be installed
    on Azure, DigitalOcean, another Linux VPS, or a portable PC profile.
    """

    if require_systemd_capability and not profile.capabilities.get("systemd_timers", False):
        raise RuntimeError(f"Runtime profile {profile.name!r} does not enable systemd_timers")

    source = Path(source_dir)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    py = Path(python_path) if python_path is not None else _default_python_path(profile)
    env = Path(env_file) if env_file is not None else _default_env_file(profile)

    rendered: list[dict[str, str]] = []
    for unit_path in sorted(source.iterdir()):
        if unit_path.name.startswith(".") or unit_path.name.startswith("._"):
            continue
        if unit_path.suffix not in {".service", ".timer"}:
            continue
        lines = unit_path.read_text(encoding="utf-8").splitlines()
        if unit_path.suffix == ".service":
            lines = [
                _rewrite_systemd_line(line, profile=profile, python_path=py, env_file=env)
                for line in lines
            ]
            service_identity = _service_identity_lines(profile)
            if service_identity and not any(line.startswith("User=") for line in lines):
                try:
                    service_index = next(index for index, line in enumerate(lines) if line.strip() == "[Service]")
                except StopIteration:
                    service_index = -1
                if service_index >= 0:
                    lines[service_index + 1 : service_index + 1] = service_identity
            try:
                env_file_index = next(index for index, line in enumerate(lines) if line.startswith("EnvironmentFile="))
            except StopIteration:
                env_file_index = -1
            if env_file_index >= 0:
                lines[env_file_index + 1 : env_file_index + 1] = _safe_environment_lines(profile)
        target = output / unit_path.name
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        rendered.append({"name": unit_path.name, "path": str(target)})

    unit_names = [item["name"] for item in rendered]
    return {
        "profile": profile.name,
        "source_dir": str(source),
        "output_dir": str(output),
        "units": rendered,
        "commands": _install_commands(output, unit_names),
    }
