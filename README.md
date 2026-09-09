# GetInformation Codex Runtime

## Retired Azure Production Source (2026-09-09)

This archive branch preserves the deployed code recovered from the Azure VPS.
The active release was `target-radar-review-routing-r20260901T113139Z`, pointing
to `target-radar-public-following-r20260831T153952Z`. Databases, source captures,
reports, credentials, and runtime environments are not included in this Git
snapshot. Recovery data is kept in the private local Azure exit backup.

This branch is archival source material. It must not reactivate Azure resources
or schedules without explicit approval and a fresh budget review.

Codex-only VPS harness for the GetInformation system.

The production runtime is deterministic Python plus systemd timers. Codex is used for judgment,
writing, repair, and review through `codex exec --json` or the Codex SDK. OpenClaw is not required.

## Runtime Layers

```text
systemd timers
  -> Python contracts
    -> collectors / normalizers / routers / quality gates
    -> Postgres + JSONL + SQLite run capsules
    -> Codex exec / SDK for judgment, writing, repair, review
```

## Quick Start

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
python scripts/preflight.py --contract contracts/daily.yaml
python scripts/run_contract.py --contract contracts/daily.yaml --dry-run
pytest
```

## Local Environment Variables

Store local secrets in `.env`. This file is ignored by git.

```bash
cp .env.example .env
chmod 600 .env
```

Then edit `.env` and set:

```bash
ZHIHU_ACCESS_SECRET=your_zhihu_access_secret_here
ZHIHU_API_KEY=your_zhihu_access_secret_here
```

The official Zhihu search skill reads `ZHIHU_ACCESS_SECRET`. `ZHIHU_API_KEY` is kept as a
project-level alias for future collectors.

Configured repo-local Zhihu skills:

```text
.codex/skills/zhihu-search/  # Zhihu public content search, daily quota observed: 1 / 1000
.codex/skills/global-search/ # Web-wide search, daily quota observed: 0 / 1000
.codex/skills/hot-list/      # Zhihu hot list, daily quota observed: 0 / 10
.codex/skills/zhida/         # Zhihu direct answer, daily quota observed: 0 / 10
```

Logged-in Safari collection snapshots use a temporary Safari tab and close it by default:

```bash
python3 scripts/zhihu_safari_collection_snapshot.py \
  --collection-url https://www.zhihu.com/collection/747285069 \
  --pages 42 \
  --output-dir artifacts/personal-feeds/zhihu-collection-747285069/dom-snapshot-$(date +%F)
```

Prerequisite: Safari -> Develop -> Allow JavaScript from Apple Events.

The Safari path is "foreground friendly" but not fully headless: it avoids explicitly activating
Safari and restores the previously frontmost app after page changes. For completely non-disruptive
collection, use a dedicated browser profile with a headless collector instead of Safari GUI.

Load the file for one shell session:

```bash
set -a
. ./.env
set +a
```

Verify only that the variable exists, without printing the secret:

```bash
python3 - <<'PY'
import os
print("ZHIHU_API_KEY loaded:", bool(os.environ.get("ZHIHU_API_KEY")))
PY
```

On VPS/systemd, put the same variable in `/opt/getinformation/secrets/env/getinformation.env`
with `chmod 600`. The systemd service files already read that environment file.

## Storage

- Postgres is the long-term runtime truth.
- SQLite capsules make each run portable and replayable.
- JSONL logs preserve raw audit evidence.
- Markdown/HTML outputs remain human and agent readable.
- `rclone` syncs archives to any S3-compatible remote.

## Codex Auth

The default VPS path uses ChatGPT account auth. Treat `~/.codex/auth.json` as a server secret.
Do not commit it, copy it into artifacts, or sync it through regular backups.
