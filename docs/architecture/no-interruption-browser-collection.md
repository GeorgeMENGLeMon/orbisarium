# No-Interruption Browser Collection

Date: 2026-05-26

## Summary

Logged-in browser collection is still the best fallback for sources that do not expose full text
through a public API, such as Zhihu saved answers. It should not use the user's daily foreground
browser as the routine runtime.

The current production-biased design is:

```text
dedicated browser profile
  -> Playwright persistent context
  -> DOM/readability extraction first
  -> Accessibility extraction only as manual fallback
  -> raw HTML/text/screenshots/artifacts
  -> candidate queue / report pipeline
```

## Why The Earlier Chrome AX Mode Disturbs Work

The current local `chrome_ax` collector drives the visible Chrome window and reads the macOS
Accessibility tree. This works, but it can steal focus because Accessibility sees the active app
surface. It is good for rescue/manual collection, not ideal for a high-frequency private feed.

## Preferred Runtime Modes

### Mode A: Dedicated Playwright Profile On Local Mac

Use when collecting on the local machine without interrupting normal Safari/Chrome use.

```text
.secrets/browser-profiles/zhihu/
  Chrome profile with Zhihu login
```

Collector behavior:

- Launch Chromium/Chrome with `launchPersistentContext`.
- Use the dedicated profile, not the default daily Chrome profile.
- Scheduled collection should run headless by default.
- If a source repeatedly lands on verification/login/blank pages in headless mode, mark it
  blocked and require an explicit profile refresh step instead of silently downgrading to a
  visible collector.
- Extract DOM/readability text through Playwright, not through foreground Accessibility.
- Save screenshots only for high-value or failed pages.

Benefits:

- Does not touch the user's normal browser session.
- Can run from `launchd`/cron/systemd without opening visible tabs.
- Login state can be reused after manual login.
- Failure is isolated from daily browsing.

Limits:

- Some sites detect headless or unusual network/browser state.
- If verification appears, the collector must pause and ask for manual login/verification.
- Browser profile files are secrets and must never be committed or uploaded to normal artifacts.
- X in particular may keep a profile cookie-valid but still route headless sessions to a landing
  or re-login flow. Treat that as `blocked_login_required`, not success.

### Mode B: VPS Headed Browser Under Virtual Display

Use for the production server.

```text
systemd service
  -> Xvfb / noVNC / Playwright headed Chromium
  -> persistent profile under /opt/getinformation/secrets/browser-profiles/<source>
```

Login process:

1. Start a temporary VNC/noVNC session or SSH tunnel to the VPS browser.
2. Manually log into Zhihu or another site once.
3. Close the VNC UI; keep only the persistent profile on disk.
4. Scheduled collectors reuse the profile.

Benefits:

- Runs after SSH disconnects.
- Does not depend on the local laptop being open.
- Migratable if profiles/secrets are backed up separately and encrypted.

Limits:

- Some services bind sessions to IP/device and may require re-login after VPS migration.
- Treat profile files like credentials.
- Do not bypass captcha, paywalls, or access controls.

### Mode B.5: Manual Profile Refresh

Use when the scheduled headless collector reports `blocked_login_required`.

```text
dedicated profile
  -> temporary headed login session
  -> manual user login / verification
  -> close window
  -> resume headless scheduled collectors
```

Examples:

- `npm run zhihu:profile-login`
- `npm run x:profile-login`
- `npm run x:profile-smoke`

### Mode C: Accessibility Rescue Mode

Use only for manual rescue when DOM extraction fails.

```text
visible Chrome/Safari tab
  -> macOS Accessibility tree
  -> artifact capture
```

This may affect the foreground window. It should be explicitly invoked, not scheduled.

## Zhihu Production Collector Chain

```text
local cache
-> official Zhihu API search/hotlist for discovery and metadata
-> dedicated logged-in browser profile for top-K full text
-> API summary fallback for pages that do not expose body text
-> manual review queue for verification/captcha/blocked pages
```

Status semantics:

- `fetched`: browser-verified full text.
- `api_text_snapshot`: official API summary/snippet, not original full text.
- `needs_browser_text`: URL known, browser did not expose useful text.
- `blocked_verification`: login/captcha/account verification page.
- `failed`: collector/runtime failure.

## Scheduling Rule

Frequent discovery does not mean frequent full-text scraping.

Recommended daily budget:

- Zhihu search/hotlist discovery: every 1-4 hours within API quota.
- Home/recommendation/collection list snapshots: 2-6 times per day.
- Full-text browser capture: top 20-60 candidates per day, plus manual priority items.
- Rescue Accessibility capture: manual only.

This prevents the account from looking like an automated browser while still feeding the daily
report with fresh, relevant material.

## Current Runtime Rule

- Routine private-source collection should not use `connectOverCDP` against a visible Chrome app.
- CDP remains acceptable for manual diagnostics only.
- Scheduled runs should use:

```text
launchPersistentContext(headless)
-> dedicated private profile
-> blocked_login_required / blocked_verification on failure
-> QA report + repair queue
```

## Security Rule

- `.env`, `.secrets/`, browser profiles, cookies, and `auth.json` are secret material.
- Do not sync them into normal artifacts, reports, Git, or shared backups.
- Encrypted backup is allowed for migration, but the restore runbook must require manual approval.
