# Zhihu Browser Profile Collector

## Purpose

Zhihu OpenAPI search is useful for discovery, ranking, hot list, and metadata, but it returns search snapshots rather than guaranteed full answer/article bodies. For exact private collection detail capture, the system uses a dedicated Chrome/Playwright profile.

This profile is separate from the user's daily Safari or Chrome profile. It stores login state under `.secrets/browser-profiles/zhihu/`, which is ignored by git and must be treated like a secret.

## Roles

```text
Zhihu OpenAPI
  -> search / hot list / metadata / discovery

Dedicated Playwright profile
  -> logged-in page access / exact URL detail text / screenshots

SQLite
  -> detail status, artifacts, provenance, normalized events
```

## One-Time Login

Run this from the repo root:

```bash
npm install
npm run zhihu:profile-login -- --hold-seconds 180
```

A separate Chrome window opens with the dedicated profile. Log into Zhihu there. When the script exits, the profile remains stored in `.secrets/browser-profiles/zhihu/`.

Do not copy this profile into reports, backups, git, or shared artifacts.

## Detail Collection

After login, collect high-value item details without taking over the foreground browser:

```bash
PYTHONPATH=src python3 scripts/zhihu_detail_collect.py \
  --db artifacts/personal-feeds/personal-feeds.sqlite \
  --output-dir artifacts/personal-feeds/zhihu-detail-playwright-$(date +%F) \
  --fetcher playwright_profile \
  --limit 30 \
  --min-score 70 \
  --include-existing \
  --playwright-screenshot
```

Default behavior is headless. For debugging:

```bash
PYTHONPATH=src python3 scripts/zhihu_detail_collect.py \
  --db artifacts/personal-feeds/personal-feeds.sqlite \
  --output-dir artifacts/personal-feeds/zhihu-detail-playwright-debug \
  --fetcher playwright_profile \
  --limit 1 \
  --include-existing \
  --playwright-headed \
  --playwright-screenshot
```

## Stored Statuses

- `fetched`: browser detail text was captured with enough body text.
- `blocked_verification`: Zhihu returned a login, captcha, or `account/unhuman` verification page. Do not retry aggressively or bypass it.
- `needs_browser_text`: page opened but did not expose enough body text; usually login, captcha, anti-bot, or selector drift.
- `api_text_snapshot`: Zhihu OpenAPI returned a search text snapshot.
- `api_metadata_only`: Zhihu OpenAPI returned metadata without useful text.
- `failed`: request or extraction failed.

## VPS Strategy

Do not make the VPS depend on a permanent desktop just for Zhihu private pages.

Recommended production split:

```text
VPS
  -> Zhihu OpenAPI search / hot list / metadata
  -> public web search
  -> scoring, reports, source graph, backups

Local Mac
  -> logged-in private collection detail capture
  -> manual verification when Zhihu asks for it
  -> sync extracted Markdown / JSONL / screenshots to VPS
```

If a remote browser is absolutely needed, use a temporary `Xvfb + noVNC` session only for one-time login or verification, then stop it. The normal collector should remain headless and read-only.

Avoid copying the profile from a personal browser. A dedicated profile can be encrypted and transferred to a VPS, but it is still account login state and should be handled like a password. If Zhihu flags the VPS IP or automated profile, fall back to local capture rather than trying to bypass the verification page.

## Guardrails

- The collector is read-only: no liking, commenting, following, collecting, or posting.
- Do not attempt to bypass captcha or security checks.
- Use API for broad discovery and the browser profile for exact private detail pages.
- Browser profile contents are secrets. They are deliberately excluded from git by `.gitignore`.
- Screenshots and extracted Markdown are private artifacts by default; public/social drafts must go through copyright and privacy review.
