# Research Source Access and Credentials

This runbook separates public collection, institution-authenticated reading, model access, and experiment compute. The system must remain useful when optional credentials are absent.

## What Works Without User Credentials

| Source | Current route | Credential | Runtime |
| --- | --- | --- | --- |
| arXiv | API, then RSS fallback | None | Mac or VPS |
| OpenAlex | Works API fallback | Optional `OPENALEX_API_KEY` | Mac or VPS |
| Official lab/blog pages | RSS or public HTML | None | Mac or VPS |
| Public GitHub pages/releases | Public HTML/feed | None; token can raise limits later | Mac or VPS |
| Public YouTube metadata | Channel RSS and public video pages | None | Mac or VPS |
| User-selected Markdown/Web Clipper notes | Manual clipper intake | None | Mac only, then capsule sync |

The golden dossier path can run with a working CPA tunnel and no paid X/Grok API.

## Optional Credentials to Add

Add values only to a protected environment file. Never paste them into YAML, git, traces, reports, or chat transcripts.

| Variable | Purpose | Priority | Current implementation |
| --- | --- | --- | --- |
| `OPENALEX_API_KEY` | Higher and more reliable OpenAlex usage | Recommended | Supported by paper collector |
| `BRAVE_SEARCH_API_KEY` | Public web and targeted `site:x.com` backfill | Recommended | Supported by X and exploration collectors |
| `IEEE_XPLORE_API_KEY` | IEEE metadata search | Optional | Connector still to be implemented and fixture-tested |
| `SEMANTIC_SCHOLAR_API_KEY` | Higher-rate paper/citation enrichment | Optional | Connector still to be implemented and fixture-tested |
| `YOUTUBE_API_KEY` | Larger channel/video discovery surface | Optional | RSS path works without it; API connector is future work |

On the VPS, store secrets at:

```text
/opt/getinformation/secrets/env/getinformation.env
```

The file must be owned by the service account or root and have mode `0600`. A secret inventory may report presence, but must never print values.

## CPA Model Access Through the VPS

The local research process reaches the VPS-only CPA endpoint through a loopback SSH tunnel. Start or verify it with:

```bash
scripts/ensure_cpa_tunnel.sh
```

Defaults:

```text
SSH alias: info
local endpoint: http://127.0.0.1:18317/v1
remote endpoint: 127.0.0.1:8081
```

The helper carries no model credential. The API key remains in the protected runtime environment, while the tunnel binds only to local loopback.

## HUST Library and Licensed Databases

Public resource discovery and licensed full-text access are different capabilities.

1. Use the public HUST database directory to discover databases and coverage.
2. Use a dedicated Mac-local browser profile for institution-authenticated reading.
3. Complete login or verification interactively when the session expires.
4. Save allowed articles through the manual capture bundle or an approved provider export.
5. Import the resulting local capsule into GetInformation with `private_personalized` or `institution_licensed` provenance.

Do not send a library password, raw cookie, session token, or browser profile to the VPS. Do not assume a normal reading subscription grants automated text-and-data-mining rights. For a database that matters at scale, ask the library/vendor for its official API, export, or TDM terms before enabling batch full-text collection.

The HUST navigation frontend uses its own request wrapper and session behavior. GetInformation should integrate it through a user-authorized local browser connector, not reproduce or bypass its authentication controls.

## Video-to-Research Workflow

The portable workflow is:

```text
channel RSS / curated source
-> video metadata and thumbnail
-> official captions when available
-> local transcription when permitted and captions are absent
-> timestamped transcript chunks
-> people/topic/paper links
-> deep-research and invention lanes
```

Large audio/video files are temporary cache objects. Store transcript text, timestamps, provenance, and selected evidence images long term; expire the downloaded media under the storage policy unless it is explicitly pinned.

## Compute and GPU Policy

Collection, graph construction, search, report rendering, and model-orchestrated research do not require a local GPU. Most smoke tests and small reproductions should start on CPU or the Mac.

An experiment may request GPU compute only after its blueprint names:

- dataset and code revision;
- baseline and metric;
- estimated VRAM and wall time;
- budget ceiling;
- falsification criterion;
- artifact retention policy.

Prefer an ephemeral environment (school cluster, Colab/Kaggle where appropriate, or a short-lived cloud GPU) over a permanently attached Azure GPU. Azure for Students credit and regional quota availability must be checked before each allocation; the system must not provision a GPU automatically.

## User Action Checklist

Only these items need user action now:

- Keep the `info` SSH alias functional.
- Keep CPA authentication valid on the VPS.
- Optionally add `OPENALEX_API_KEY` and `BRAVE_SEARCH_API_KEY` to the protected VPS environment.
- Log in once through a dedicated local HUST browser profile when licensed material is needed.
- Confirm vendor/TDM permission before any licensed database is collected at scale.
- Approve GPU cost only when a concrete experiment blueprint reaches the execution queue.

Everything else should degrade to an explicit `blocked` or fallback state rather than fabricate a successful collection.

## Official References

- OpenAlex authentication: <https://developers.openalex.org/guides/authentication>
- arXiv API: <https://info.arxiv.org/help/api/index.html>
- IEEE APIs: <https://developer.ieee.org/docs/read/Home>
- HUST database navigation: <https://libresource.hust.edu.cn/next/resource/databases/navigation>
- HUST library resources: <https://lib.hust.edu.cn/index.html#/resource>
- Azure for Students: <https://learn.microsoft.com/en-us/azure/education-hub/about-azure-for-students>
