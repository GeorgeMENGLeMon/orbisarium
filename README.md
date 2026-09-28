# GetInformation Codex Runtime

## Local Workbench Dogfood

[Workbench：启动、使用与代码导览](webui/README.md)。本机运行的三栏阅读工作台，
支持真实公开资料、搜索与人物筛选、收藏、继续阅读、手动添加 HTML 文章和刷新三个官方来源。
从仓库根目录运行 `python3 scripts/workbench.py start`；首次安装见指南。
仅使用本地 SQLite，不依赖 VPS、模型密钥或定时任务。
网络失败与未分析状态明确显示；这不是完整自动研究系统的验收结论。

[Figma 与 Workbench 实现对照](docs/architecture/figma-workbench-alignment.md)：
设计节点、已实现与待实现状态，以及设计 chat 与工程协作的固定入口。

## Research Reading Library

[研究参考库：从这里开始](docs/research/README.md) ·
[完整来源索引](docs/research/sources.md) ·
[信息源 Library：人物与 Lab](docs/research/source-atlas/README.md)

面向个人阅读的六组专题导读，整理项目背后的文章、论文、实践与设计参考。
这些是研究与设计依据，不代表相关能力已经接入或通过生产验收。

## Migration Snapshot (2026-09-09)

This repository preserves the current source code and uncommitted project work
from `goal/shunyu-agent-systems-golden` (base commit `22849db75`). It is a recovery
snapshot, not a claim that production acceptance is complete. Do not enable the
included cloud timers or deployment templates without a new budget review.

Databases, collected source material, reports, run history, and authentication
files are deliberately not stored in Git. The Azure exit backup is kept locally
in a restricted directory. See [migration notes](docs/operations/azure-exit-20260909.md).

The recovered main branch now has portable migration tests and a verified fix for
Expert Lens result finalization. See [validation and integration status](docs/operations/recovery-validation-20260909.md)
for test coverage, skipped external checks, and the reader-branch merge boundary.

Codex-only VPS harness for the GetInformation system.

The runtime design is deterministic Python plus systemd timers; deployment and
schedules are currently paused. Codex is used for judgment,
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

Production HotpotQA checks need a separately retained, frozen data export. They
are explicitly skipped in a source-only checkout. To run them without adding
private artifacts to Git:

```bash
GETINFO_TEST_HOTPOTQA_AUTHORITY_ROOT=/path/to/frozen-validation \
  pytest tests/test_hotpotqa_benchmark.py tests/test_hotpotqa_experiment_request.py
```

The directory must contain the original source JSON and the `hotpotqa/benchmark`
and `hotpotqa/experiment` exports. A configured but incomplete export fails the
tests; it is never treated as a successful or skipped production check.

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
