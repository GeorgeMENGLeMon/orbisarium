#!/usr/bin/env bash
set -euo pipefail

# Install Sub2API beside CLIProxyAPI on a small Ubuntu VPS. The service stays
# loopback-only; use an SSH tunnel for the admin UI and API.

VERSION="${SUB2API_VERSION:-v0.1.151}"
VERSION_NUMBER="${VERSION#v}"
INSTALL_ROOT="${SUB2API_INSTALL_ROOT:-/opt/sub2api}"
SERVICE_USER="${SUB2API_SERVICE_USER:-sub2api}"
SERVER_PORT="${SUB2API_SERVER_PORT:-8081}"
REDIS_PORT="${SUB2API_REDIS_PORT:-6380}"
SWAP_PATH="${SUB2API_SWAP_PATH:-/swapfile-getinfo}"
SWAP_SIZE="${SUB2API_SWAP_SIZE:-2G}"
POSTGRES_UNIT="${SUB2API_POSTGRES_UNIT:-postgresql@16-main.service}"
RELEASE_ROOT="https://github.com/Wei-Shaw/sub2api/releases/download/${VERSION}"
ARCHIVE="sub2api_${VERSION_NUMBER}_linux_amd64.tar.gz"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "install_sub2api_host.sh must run as root" >&2
  exit 1
fi

if [[ "$(uname -m)" != "x86_64" ]]; then
  echo "This installer currently pins the official linux_amd64 release." >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq ca-certificates curl openssl redis-server

# The Azure B2ats_v2 host has 1 GiB RAM. PostgreSQL was previously OOM-killed,
# so a persistent swap file is a prerequisite for safely adding the gateway.
if ! swapon --show=NAME --noheadings | grep -Fxq "${SWAP_PATH}"; then
  if [[ ! -f "${SWAP_PATH}" ]]; then
    fallocate -l "${SWAP_SIZE}" "${SWAP_PATH}"
    chmod 600 "${SWAP_PATH}"
    mkswap "${SWAP_PATH}" >/dev/null
  fi
  swapon "${SWAP_PATH}"
fi
if ! grep -Fq "${SWAP_PATH} none swap sw 0 0" /etc/fstab; then
  printf '%s\n' "${SWAP_PATH} none swap sw 0 0" >> /etc/fstab
fi

if ! id "${SERVICE_USER}" >/dev/null 2>&1; then
  useradd --system --home-dir "${INSTALL_ROOT}" --shell /usr/sbin/nologin "${SERVICE_USER}"
fi

install -d -m 0750 -o "${SERVICE_USER}" -g "${SERVICE_USER}" \
  "${INSTALL_ROOT}" \
  "${INSTALL_ROOT}/bin" \
  "${INSTALL_ROOT}/data" \
  "${INSTALL_ROOT}/data/redis" \
  "${INSTALL_ROOT}/etc" \
  "${INSTALL_ROOT}/logs"

tmp_dir="$(mktemp -d)"
trap 'rm -rf "${tmp_dir}"' EXIT
curl -fsSL "${RELEASE_ROOT}/${ARCHIVE}" -o "${tmp_dir}/${ARCHIVE}"
curl -fsSL "${RELEASE_ROOT}/checksums.txt" -o "${tmp_dir}/checksums.txt"
expected="$(awk -v archive="${ARCHIVE}" '$2 == archive {print $1}' "${tmp_dir}/checksums.txt")"
actual="$(sha256sum "${tmp_dir}/${ARCHIVE}" | awk '{print $1}')"
if [[ -z "${expected}" || "${expected}" != "${actual}" ]]; then
  echo "Sub2API checksum verification failed" >&2
  exit 1
fi
tar -xzf "${tmp_dir}/${ARCHIVE}" -C "${tmp_dir}"
install -m 0755 -o root -g root "${tmp_dir}/sub2api" "${INSTALL_ROOT}/bin/sub2api"
printf '%s\n' "${VERSION}" > "${INSTALL_ROOT}/VERSION"
chmod 0644 "${INSTALL_ROOT}/VERSION"

env_file="${INSTALL_ROOT}/etc/sub2api.env"
if [[ ! -f "${env_file}" ]]; then
  database_password="$(openssl rand -hex 24)"
  redis_password="$(openssl rand -hex 24)"
  admin_password="$(openssl rand -base64 24 | tr -d '/+=' | head -c 28)"
  jwt_secret="$(openssl rand -hex 32)"
  totp_key="$(openssl rand -hex 32)"
  umask 0077
  {
    printf 'AUTO_SETUP=true\n'
    printf 'RUN_MODE=simple\n'
    printf 'SERVER_MODE=release\n'
    printf 'SERVER_HOST=127.0.0.1\n'
    printf 'SERVER_PORT=%s\n' "${SERVER_PORT}"
    printf 'DATA_DIR=%s/data\n' "${INSTALL_ROOT}"
    printf 'DATABASE_HOST=127.0.0.1\n'
    printf 'DATABASE_PORT=5432\n'
    printf 'DATABASE_USER=sub2api\n'
    printf 'DATABASE_PASSWORD=%s\n' "${database_password}"
    printf 'DATABASE_DBNAME=sub2api\n'
    printf 'DATABASE_SSLMODE=disable\n'
    printf 'DATABASE_MAX_OPEN_CONNS=8\n'
    printf 'DATABASE_MAX_IDLE_CONNS=2\n'
    printf 'DATABASE_CONN_MAX_LIFETIME_MINUTES=15\n'
    printf 'DATABASE_CONN_MAX_IDLE_TIME_MINUTES=3\n'
    printf 'REDIS_HOST=127.0.0.1\n'
    printf 'REDIS_PORT=%s\n' "${REDIS_PORT}"
    printf 'REDIS_PASSWORD=%s\n' "${redis_password}"
    printf 'REDIS_DB=0\n'
    printf 'REDIS_POOL_SIZE=16\n'
    printf 'REDIS_MIN_IDLE_CONNS=1\n'
    printf 'ADMIN_EMAIL=admin@getinformation.local\n'
    printf 'ADMIN_PASSWORD=%s\n' "${admin_password}"
    printf 'JWT_SECRET=%s\n' "${jwt_secret}"
    printf 'JWT_EXPIRE_HOUR=24\n'
    printf 'TOTP_ENCRYPTION_KEY=%s\n' "${totp_key}"
    printf 'TZ=Asia/Shanghai\n'
    printf 'LOG_LEVEL=info\n'
    printf 'LOG_OUTPUT_TO_STDOUT=true\n'
    printf 'LOG_OUTPUT_TO_FILE=true\n'
    printf 'LOG_ROTATION_MAX_SIZE_MB=25\n'
    printf 'LOG_ROTATION_MAX_BACKUPS=3\n'
    printf 'LOG_ROTATION_MAX_AGE_DAYS=7\n'
    printf 'LOG_ROTATION_COMPRESS=true\n'
  } > "${env_file}"
  chmod 0640 "${env_file}"
  chown root:"${SERVICE_USER}" "${env_file}"
fi

set -a
# shellcheck disable=SC1090
source "${env_file}"
set +a

systemctl enable --now "${POSTGRES_UNIT}"
if ! sudo -u postgres psql -Atqc "select 1 from pg_roles where rolname='sub2api'" | grep -qx 1; then
  sudo -u postgres createuser --login sub2api
fi
sudo -u postgres psql -v ON_ERROR_STOP=1 >/dev/null <<SQL
ALTER ROLE sub2api WITH PASSWORD '${DATABASE_PASSWORD}';
SQL
if ! sudo -u postgres psql -Atqc "select 1 from pg_database where datname='sub2api'" | grep -qx 1; then
  sudo -u postgres createdb --owner=sub2api sub2api
fi

redis_config="${INSTALL_ROOT}/etc/redis.conf"
{
  printf 'bind 127.0.0.1\n'
  printf 'protected-mode yes\n'
  printf 'port %s\n' "${REDIS_PORT}"
  printf 'daemonize no\n'
  printf 'supervised systemd\n'
  printf 'dir %s/data/redis\n' "${INSTALL_ROOT}"
  printf 'dbfilename dump.rdb\n'
  printf 'appendonly yes\n'
  printf 'appendfsync everysec\n'
  printf 'maxmemory 64mb\n'
  printf 'maxmemory-policy allkeys-lru\n'
  printf 'requirepass %s\n' "${REDIS_PASSWORD}"
} > "${redis_config}"
chmod 0640 "${redis_config}"
chown root:"${SERVICE_USER}" "${redis_config}"

cat > /etc/systemd/system/sub2api-redis.service <<EOF
[Unit]
Description=Sub2API dedicated Redis
After=network.target

[Service]
Type=notify
User=${SERVICE_USER}
Group=${SERVICE_USER}
ExecStart=/usr/bin/redis-server ${redis_config}
EnvironmentFile=${env_file}
Restart=on-failure
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=${INSTALL_ROOT}/data/redis

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/sub2api.service <<EOF
[Unit]
Description=Sub2API AI subscription gateway
Documentation=https://github.com/Wei-Shaw/sub2api
After=network.target ${POSTGRES_UNIT} sub2api-redis.service
Requires=${POSTGRES_UNIT} sub2api-redis.service

[Service]
Type=simple
User=${SERVICE_USER}
Group=${SERVICE_USER}
WorkingDirectory=${INSTALL_ROOT}
EnvironmentFile=${env_file}
ExecStart=${INSTALL_ROOT}/bin/sub2api
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=${INSTALL_ROOT}/data ${INSTALL_ROOT}/logs
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now sub2api-redis.service
systemctl enable --now sub2api.service

for _ in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${SERVER_PORT}/health" >/dev/null; then
    echo "Sub2API ${VERSION} is healthy on 127.0.0.1:${SERVER_PORT}"
    exit 0
  fi
  sleep 2
done

systemctl status sub2api.service --no-pager -l >&2 || true
journalctl -u sub2api.service --no-pager -n 80 >&2 || true
exit 1
