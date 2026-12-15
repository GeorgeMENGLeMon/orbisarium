# StudyOS Draft Queue Integration

GetInformation exports private reading products into a draft queue instead of writing directly into final StudyOS knowledge folders.

## Default behavior

- On the Mac, if `/Users/mengqingliu/StudyOS` exists, exports go to `/Users/mengqingliu/StudyOS/_Inbox/GetInformation`.
- On VPS or any machine without the StudyOS vault, exports go to the current run artifact directory under `studyos-drafts`.
- The exporter writes a `studyos_exports` row so WebUI and future curator jobs can inspect export status.

## Environment overrides

```bash
GETINFO_STUDYOS_VAULT=/Users/mengqingliu/StudyOS
GETINFO_STUDYOS_DRAFT_ROOT=/Users/mengqingliu/StudyOS/_Inbox/GetInformation
```

`GETINFO_STUDYOS_DRAFT_ROOT` wins when both are set.

## Contract step

`contracts/daily-heavy-intelligence.yaml` now runs `studyos.export` after `report.generate` for:

- `ai_daily_brief_obsidian_private`
- `research_brief`
- `ai_daily_brief_en`

## Privacy boundary

The exporter only copies rendered Markdown reports and prepends frontmatter with run/report/evidence metadata. It does not copy browser profiles, secrets, API keys, or private login state.
