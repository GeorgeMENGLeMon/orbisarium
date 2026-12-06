#!/usr/bin/env bash
set -euo pipefail

PREDICT_USER="getinfo-predict"
EVAL_USER="getinfo-eval"

INSTALL_PARENT="/opt"
HOTPOTQA_HOME="/opt/getinformation-hotpotqa"
RUNTIME_PARENT="/opt/getinformation-hotpotqa/runtime"
CODE_ROOT="/opt/getinformation-hotpotqa/runtime/code"
DEPENDENCY_ROOT="/opt/getinformation-hotpotqa/runtime/dependencies"
SOURCE_ROOT="/opt/getinformation-hotpotqa/runtime/source-capsules"
OPERATOR_STATE_ROOT="/opt/getinformation-hotpotqa/runtime/operator-state"
RUNS_ROOT="/opt/getinformation-hotpotqa/runtime/runs"
AUTHORITY_ROOT="/opt/getinformation-hotpotqa/runtime/authority"
RECEIPTS_ROOT="/opt/getinformation-hotpotqa/runtime/authority/receipts"
PROVIDER_EVENTS_ROOT="/opt/getinformation-hotpotqa/runtime/authority/provider-events"
DATA_ROOT="/opt/getinformation-hotpotqa/data"
ARTIFACTS_ROOT="/opt/getinformation-hotpotqa/artifacts"
SECRET_PARENT="/opt/getinformation-hotpotqa/secrets"
SECRET_ROOT="/opt/getinformation-hotpotqa/secrets/hotpotqa"
AUTHORITY_KEY="/opt/getinformation-hotpotqa/secrets/hotpotqa/authority.key"

MODE=""

usage() {
  printf 'Usage: %s --check | --apply\n' "${0##*/}" >&2
}

die() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

case "${1:-}" in
  --check|--apply)
    MODE="$1"
    ;;
  *)
    usage
    exit 2
    ;;
esac
if [[ "$#" -ne 1 ]]; then
  usage
  exit 2
fi

# The root gate intentionally precedes every mutating command.
if [[ "${MODE}" == "--apply" && "${EUID}" -ne 0 ]]; then
  die "--apply must run as root"
fi

PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
LC_ALL=C
export PATH
export LC_ALL

require_command() {
  command -v "$1" >/dev/null 2>&1 || die "required command is unavailable: $1"
}

for command_name in id getent stat awk install groupadd useradd chown chmod python3; do
  require_command "${command_name}"
done

path_exists_no_follow() {
  [[ -e "$1" || -L "$1" ]]
}

validate_secure_parent() {
  local path="$1"
  local file_type owner group mode mode_value

  if [[ -L "${path}" ]]; then
    printf 'ERROR: path is a symlink: %s\n' "${path}" >&2
    return 1
  fi
  if [[ ! -d "${path}" ]]; then
    printf 'ERROR: required parent directory is missing: %s\n' "${path}" >&2
    return 1
  fi
  file_type="$(stat -c '%F' -- "${path}")" || return 1
  owner="$(stat -c '%u' -- "${path}")" || return 1
  group="$(stat -c '%g' -- "${path}")" || return 1
  mode="$(stat -c '%a' -- "${path}")" || return 1
  if [[ ! "${mode}" =~ ^[0-7]{3,4}$ ]]; then
    printf 'ERROR: secure parent has an invalid mode: %s\n' "${path}" >&2
    return 1
  fi
  mode_value=$((8#${mode}))
  if [[ "${file_type}" != "directory" || "${owner}" != "0" || "${group}" != "0" ]] \
    || (( (mode_value & 0022) != 0 || (mode_value & 0100) == 0 )); then
    printf \
      'ERROR: parent must be root:root, owner-traversable, and not group/world writable: %s\n' \
      "${path}" >&2
    return 1
  fi
}

validate_directory() {
  local path="$1"
  local expected_mode="$2"
  local file_type owner group mode

  if [[ -L "${path}" ]]; then
    printf 'ERROR: managed directory is a symlink: %s\n' "${path}" >&2
    return 1
  fi
  if [[ ! -d "${path}" ]]; then
    printf 'ERROR: managed directory is missing or not a directory: %s\n' "${path}" >&2
    return 1
  fi
  file_type="$(stat -c '%F' -- "${path}")" || return 1
  owner="$(stat -c '%u' -- "${path}")" || return 1
  group="$(stat -c '%g' -- "${path}")" || return 1
  mode="$(stat -c '%a' -- "${path}")" || return 1
  if [[ "${file_type}" != "directory" \
    || "${owner}" != "0" \
    || "${group}" != "0" \
    || "${mode}" != "${expected_mode#0}" ]]; then
    printf 'ERROR: directory must be root:root %s: %s\n' "${expected_mode}" "${path}" >&2
    return 1
  fi
}

ensure_directory() {
  local path="$1"
  local expected_mode="$2"

  if path_exists_no_follow "${path}"; then
    if [[ -L "${path}" || ! -d "${path}" ]]; then
      die "refusing to replace non-directory or symlink path: ${path}"
    fi
    chown root:root -- "${path}"
    chmod "${expected_mode}" -- "${path}"
  else
    install -d -o root -g root -m "${expected_mode}" -- "${path}"
  fi
  validate_directory "${path}" "${expected_mode}" || die "directory validation failed: ${path}"
}

validate_service_identity() {
  local user="$1"
  local passwd_record group_record username uid gid home shell
  local group_name group_gid group_members collision

  passwd_record="$(getent passwd "${user}")" || {
    printf 'ERROR: service user is missing: %s\n' "${user}" >&2
    return 1
  }
  IFS=: read -r username _ uid gid _ home shell <<<"${passwd_record}"
  if [[ "${username}" != "${user}" || -z "${uid}" || -z "${gid}" ]]; then
    printf 'ERROR: malformed passwd identity: %s\n' "${user}" >&2
    return 1
  fi
  case "${shell}" in
    /usr/sbin/nologin|/sbin/nologin)
      ;;
    *)
      printf 'ERROR: service user does not have a nologin shell: %s\n' "${user}" >&2
      return 1
      ;;
  esac
  if [[ "${home}" != "/nonexistent" ]]; then
    printf 'ERROR: service user has an unexpected home directory: %s\n' "${user}" >&2
    return 1
  fi

  group_record="$(getent group "${user}")" || {
    printf 'ERROR: dedicated primary group is missing: %s\n' "${user}" >&2
    return 1
  }
  IFS=: read -r group_name _ group_gid group_members <<<"${group_record}"
  if [[ "${group_name}" != "${user}" || "${group_gid}" != "${gid}" ]]; then
    printf 'ERROR: service user primary group is not dedicated: %s\n' "${user}" >&2
    return 1
  fi
  if [[ -n "${group_members}" ]]; then
    IFS=, read -ra explicit_members <<<"${group_members}"
    for explicit_member in "${explicit_members[@]}"; do
      if [[ "${explicit_member}" != "${user}" ]]; then
        printf 'ERROR: dedicated primary group has an unrelated member: %s\n' "${user}" >&2
        return 1
      fi
    done
  fi

  collision="$(
    getent passwd \
      | awk -F: -v expected="${user}" -v expected_uid="${uid}" \
        '$3 == expected_uid && $1 != expected {print $1}'
  )"
  if [[ -n "${collision}" ]]; then
    printf 'ERROR: service identity has a shared uid: %s\n' "${user}" >&2
    return 1
  fi
  collision="$(
    getent passwd \
      | awk -F: -v expected="${user}" -v expected_gid="${gid}" \
        '$4 == expected_gid && $1 != expected {print $1}'
  )"
  if [[ -n "${collision}" ]]; then
    printf 'ERROR: service identity has a shared primary gid: %s\n' "${user}" >&2
    return 1
  fi
}

validate_distinct_identities() {
  local predict_uid predict_gid eval_uid eval_gid

  predict_uid="$(id -u "${PREDICT_USER}")" || return 1
  predict_gid="$(id -g "${PREDICT_USER}")" || return 1
  eval_uid="$(id -u "${EVAL_USER}")" || return 1
  eval_gid="$(id -g "${EVAL_USER}")" || return 1
  if [[ "${predict_uid}" == "${eval_uid}" || "${predict_gid}" == "${eval_gid}" ]]; then
    printf 'ERROR: prediction and evaluation identities have a shared uid or gid\n' >&2
    return 1
  fi
}

resolve_nologin_shell() {
  local candidate
  for candidate in /usr/sbin/nologin /sbin/nologin; do
    if [[ -x "${candidate}" ]]; then
      printf '%s\n' "${candidate}"
      return 0
    fi
  done
  return 1
}

ensure_service_identity() {
  local user="$1"
  local group_record group_gid group_members collision nologin_shell

  if getent passwd "${user}" >/dev/null 2>&1; then
    validate_service_identity "${user}" || die "existing service identity is unsafe: ${user}"
    return 0
  fi

  if group_record="$(getent group "${user}" 2>/dev/null)"; then
    IFS=: read -r _ _ group_gid group_members <<<"${group_record}"
    collision="$(
      getent passwd \
        | awk -F: -v expected_gid="${group_gid}" '$4 == expected_gid {print $1}'
    )"
    if [[ -n "${group_members}" || -n "${collision}" ]]; then
      die "refusing to reuse occupied service group: ${user}"
    fi
  else
    groupadd --system "${user}"
  fi

  nologin_shell="$(resolve_nologin_shell)" || die "no supported nologin shell is installed"
  useradd --system \
    --gid "${user}" \
    --home-dir /nonexistent \
    --no-create-home \
    --shell "${nologin_shell}" \
    "${user}"
  validate_service_identity "${user}" || die "new service identity failed validation: ${user}"
}

validate_authority_key() {
  local path="${AUTHORITY_KEY}"
  local file_type owner group mode size links

  if [[ -L "${path}" ]]; then
    printf 'ERROR: authority key is a symlink\n' >&2
    return 1
  fi
  if [[ ! -f "${path}" ]]; then
    printf 'ERROR: authority key is missing or not a regular file\n' >&2
    return 1
  fi
  file_type="$(stat -c '%F' -- "${path}")" || return 1
  owner="$(stat -c '%u' -- "${path}")" || return 1
  group="$(stat -c '%g' -- "${path}")" || return 1
  mode="$(stat -c '%a' -- "${path}")" || return 1
  size="$(stat -c '%s' -- "${path}")" || return 1
  links="$(stat -c '%h' -- "${path}")" || return 1
  if [[ "${file_type}" != "regular file" \
    || "${owner}" != "0" \
    || "${group}" != "0" \
    || "${mode}" != "600" \
    || "${size}" != "32" \
    || "${links}" != "1" ]]; then
    printf \
      'ERROR: authority key must be a root:root 0600 regular file of exactly 32 bytes with one link\n' \
      >&2
    return 1
  fi
}

ensure_authority_key() {
  if path_exists_no_follow "${AUTHORITY_KEY}"; then
    validate_authority_key || die "existing authority key is unsafe; it will not be replaced"
    return 0
  fi

  python3 - "${AUTHORITY_KEY}" <<'PY'
import os
import secrets
import sys
from pathlib import Path

path = Path(sys.argv[1])
parent_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
parent_fd = os.open(path.parent, parent_flags)
temporary_name = f".{path.name}.tmp.{os.getpid()}.{secrets.token_hex(8)}"
fd = -1
published = False
try:
    fd = os.open(
        temporary_name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
        dir_fd=parent_fd,
    )
    os.fchown(fd, 0, 0)
    os.fchmod(fd, 0o600)
    payload = secrets.token_bytes(32)
    offset = 0
    while offset < len(payload):
        written = os.write(fd, payload[offset:])
        if written <= 0:
            raise OSError("authority key write made no progress")
        offset += written
    os.fsync(fd)
    os.close(fd)
    fd = -1
    os.link(
        temporary_name,
        path.name,
        src_dir_fd=parent_fd,
        dst_dir_fd=parent_fd,
        follow_symlinks=False,
    )
    published = True
    os.unlink(temporary_name, dir_fd=parent_fd)
    os.fsync(parent_fd)
finally:
    if fd >= 0:
        os.close(fd)
    if not published:
        try:
            os.unlink(temporary_name, dir_fd=parent_fd)
        except FileNotFoundError:
            pass
    os.close(parent_fd)
PY
  validate_authority_key || die "new authority key failed validation"
}

check_all() {
  local failures=0

  validate_service_identity "${PREDICT_USER}" || failures=$((failures + 1))
  validate_service_identity "${EVAL_USER}" || failures=$((failures + 1))
  validate_distinct_identities || failures=$((failures + 1))
  validate_secure_parent "${INSTALL_PARENT}" || failures=$((failures + 1))
  validate_directory "${HOTPOTQA_HOME}" 0711 || failures=$((failures + 1))
  validate_directory "${RUNTIME_PARENT}" 0711 || failures=$((failures + 1))
  validate_directory "${CODE_ROOT}" 0711 || failures=$((failures + 1))
  validate_directory "${DEPENDENCY_ROOT}" 0711 || failures=$((failures + 1))
  validate_directory "${SOURCE_ROOT}" 0700 || failures=$((failures + 1))
  validate_directory "${OPERATOR_STATE_ROOT}" 0700 || failures=$((failures + 1))
  validate_directory "${RUNS_ROOT}" 0711 || failures=$((failures + 1))
  validate_directory "${AUTHORITY_ROOT}" 0700 || failures=$((failures + 1))
  validate_directory "${RECEIPTS_ROOT}" 0700 || failures=$((failures + 1))
  validate_directory "${PROVIDER_EVENTS_ROOT}" 0700 || failures=$((failures + 1))
  validate_directory "${DATA_ROOT}" 0700 || failures=$((failures + 1))
  validate_directory "${ARTIFACTS_ROOT}" 0700 || failures=$((failures + 1))
  validate_directory "${SECRET_PARENT}" 0700 || failures=$((failures + 1))
  validate_directory "${SECRET_ROOT}" 0700 || failures=$((failures + 1))
  validate_authority_key || failures=$((failures + 1))

  [[ "${failures}" -eq 0 ]]
}

if [[ "${MODE}" == "--check" ]]; then
  if check_all; then
    printf 'HotpotQA host preparation check passed.\n'
    exit 0
  fi
  printf 'HotpotQA host preparation check failed.\n' >&2
  exit 1
fi

ensure_service_identity "${PREDICT_USER}"
ensure_service_identity "${EVAL_USER}"
validate_distinct_identities || die "service identities are not independent"

validate_secure_parent "${INSTALL_PARENT}" || die "installation parent is unsafe"

ensure_directory "${HOTPOTQA_HOME}" 0711
ensure_directory "${RUNTIME_PARENT}" 0711
ensure_directory "${CODE_ROOT}" 0711
ensure_directory "${DEPENDENCY_ROOT}" 0711
ensure_directory "${SOURCE_ROOT}" 0700
ensure_directory "${OPERATOR_STATE_ROOT}" 0700
ensure_directory "${RUNS_ROOT}" 0711
ensure_directory "${AUTHORITY_ROOT}" 0700
ensure_directory "${RECEIPTS_ROOT}" 0700
ensure_directory "${PROVIDER_EVENTS_ROOT}" 0700
ensure_directory "${DATA_ROOT}" 0700
ensure_directory "${ARTIFACTS_ROOT}" 0700
ensure_directory "${SECRET_PARENT}" 0700
ensure_directory "${SECRET_ROOT}" 0700
ensure_authority_key

check_all || die "post-apply host validation failed"
printf 'HotpotQA host preparation apply passed.\n'
