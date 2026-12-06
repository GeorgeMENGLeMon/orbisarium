#!/usr/bin/env bash
set -euo pipefail

ssh_alias="${GETINFO_CPA_SSH_ALIAS:-info}"
local_host="${GETINFO_CPA_LOCAL_HOST:-127.0.0.1}"
local_port="${GETINFO_CPA_LOCAL_PORT:-18317}"
remote_host="${GETINFO_CPA_REMOTE_HOST:-127.0.0.1}"
remote_port="${GETINFO_CPA_REMOTE_PORT:-8081}"

is_listening() {
  nc -z "$local_host" "$local_port" >/dev/null 2>&1
}

if is_listening; then
  printf 'CPA tunnel already available at http://%s:%s/v1\n' "$local_host" "$local_port"
  exit 0
fi

ssh \
  -fNT \
  -L "${local_host}:${local_port}:${remote_host}:${remote_port}" \
  -o BatchMode=yes \
  -o ConnectTimeout=10 \
  -o ExitOnForwardFailure=yes \
  -o ServerAliveInterval=30 \
  -o ServerAliveCountMax=3 \
  -o LogLevel=ERROR \
  "$ssh_alias"

for _ in 1 2 3 4 5; do
  if is_listening; then
    printf 'CPA tunnel ready at http://%s:%s/v1\n' "$local_host" "$local_port"
    exit 0
  fi
  sleep 1
done

printf 'CPA tunnel did not become ready on %s:%s\n' "$local_host" "$local_port" >&2
exit 1
