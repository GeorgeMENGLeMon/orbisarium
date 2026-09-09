# High-Frequency Runtime

AI information now moves too quickly for a single daily pass. The runtime is therefore split into
fast radar, medium discovery, and slower synthesis.

## Loops

| Loop | Default | Uses Codex | Purpose |
| --- | --- | --- | --- |
| `rapid_scan` | 15m | no | Collect high-signal deltas, dedupe, queue candidates |
| `x_timeline` | 15m | no | Track P0/P1 people and X-derived graph edges |
| `source_discovery` | 4h | yes | Follow strong evidence into new people, labs, sources, and relations |
| `daily` | daily | optional | Private AI daily brief and durable knowledge output |
| `weekly_curator` | weekly | yes | Promote/degrade sources, review graph and skill evolution |

## Design Rule

High frequency does not mean high-frequency writing. The fastest jobs are deterministic Python
jobs. They should be cheap enough to run all day on a small VPS and safe enough to keep running
when the SSH terminal is closed.

Codex is called after the deterministic layer has narrowed the problem: curator proposals, report
writing, failed-run repair, and skill/source promotion reviews.

## Deployment

Install and enable the fast timers on the VPS:

```bash
sudo cp systemd/getinfo-*.service systemd/getinfo-*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now getinfo-rapid.timer getinfo-x.timer getinfo-discovery.timer
systemctl list-timers 'getinfo-*'
```

Use `tmux` for interactive supervision, debugging, and long manual Codex sessions. The production
loops themselves run under `systemd`, so they continue after SSH disconnects.
