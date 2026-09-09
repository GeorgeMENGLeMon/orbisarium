# VPS Deployment

## What To Upload

Upload the repository code and config, but not your local runtime clutter.

Push or copy:

- `src/`
- `scripts/`
- `contracts/`
- `config/`
- `systemd/`
- `docs/` if you want the runbooks on the server too
- `.codex/` repo-local skills, hooks, and config
- `README.md`, `pyproject.toml`, `docker-compose.yml`, `AGENTS.md`

Do not upload directly from your local machine as-is:

- `.venv/`
- `node_modules/`
- large local `artifacts/` snapshots unless you intentionally want seed data
- `.secrets/`
- `.env`
- browser profiles
- `~/.codex/auth.json`

## Minimum Secrets / External Support

Put secrets in `/opt/getinformation/secrets/env/getinformation.env`:

- `CODEX_AUTH_FILE` or ChatGPT account auth at `~/.codex/auth.json` if you want Codex review/writer steps
- `ZHIHU_ACCESS_SECRET` only if you want Zhihu OpenAPI search/hotlist on the server
- `BRAVE_SEARCH_API_KEY` if you later wire Brave search collector
- any future OpenAI API key only if you explicitly enable `openai_api`

Optional external support:

- `rclone` remote for artifact backup
- `Tailscale` or `Cloudflare Tunnel` for private UI access

## Current Readiness

Right now the runtime skeleton is real, but not all collectors are real.

Already implemented:

- `run_contract.py`
- `preflight.py`
- `systemd` timers/services
- candidate queue
- scoring
- Codex rerank / exec hooks
- Zhihu personal collection/detail scripts
- read-only web UI

Still placeholders today:

- most public collectors in `contracts/*.yaml` are still `collector.noop`
- several quality/report-selection steps are still `quality.noop`
- daily writer in `contracts/daily.yaml` is still `codex.noop`

So the honest state is:

- it can run continuously as a harness
- it cannot yet self-update the full public intelligence graph without more real collectors

## Deployment Steps

1. Clone the repository to `/opt/getinformation/repo`.
2. Create a Python virtual environment and install the package.
3. Put environment variables in `/opt/getinformation/secrets/env/getinformation.env`.
4. Run `python scripts/preflight.py --contract contracts/daily.yaml`.
5. Install systemd units from `systemd/`.
6. Enable timers and, if desired, the web UI service.
7. Configure `rclone` under `/opt/getinformation/secrets/rclone/`.

## Web UI

The repo now includes a lightweight read-only UI:

- launch locally with `python scripts/run_webui.py`
- default bind: `127.0.0.1:8765`
- pages:
  - `/` dashboard
  - `/runs`
  - `/reports`
  - `/db`
- systemd unit: `systemd/getinfo-webui.service`

Recommended access pattern on a VPS:

- keep it bound to `127.0.0.1`
- expose it through `Tailscale` or `Cloudflare Tunnel`
- do not open it directly to the public internet yet

Do not sync `~/.codex/auth.json` through ordinary artifact backups.
