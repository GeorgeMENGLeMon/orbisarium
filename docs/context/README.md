# GetInformation Conversation / Handoff Context

Status: active living context for long-running design/research conversations.

Updated: 2026-10-06 (final architecture/contract amendments; runtime/design unchanged).

## Purpose

This directory exists so a new ChatGPT chat, Work/Codex session, or human collaborator can resume the GetInformation project without depending on one very long chat window.

Read these in order:

1. `getinformation-chat-handoff.md` — current high-fidelity semantic handoff.
2. `getinformation-source-index.md` — links to current Figma Design, Figma Make, repo authority and historical sources.
3. `conversation-preservation.md` — how this long-running chat is archived and refreshed.
4. `../architecture/figma-visual-source-of-truth.md` — visual authority.
5. `../architecture/figma-workbench-alignment.md` — implementation/design alignment.
6. `../architecture/ui-backend-contract-v0.2.md` — behavior/data semantics.

The handoff is a **living context snapshot**, not a replacement for source artifacts.

## Current data grounding

[Current UI Data Grounding Report (2026-10-04)](ui-grounded-fixtures/README.md)
maps the real local backend to Make/UI fields and supplies offline, provenance-bearing
fixtures. It separates actual records from demo values, documents missing profile/
graph/evidence data, and does not change the Approved Figma design.

## Architecture contract review

[Research Intelligence Model V0.1](../architecture/research-intelligence-model-v0.1.md)
and its [offline contract fixtures](ui-grounded-fixtures/model-v0.1/README.md)
define two peer axes: tracked objects and research questions/threads. They refine
temporal facts, relations, search and monitoring without changing the database.
Status: **frozen artifact contract; production implementation not authorized**. Do not infer that
these contracts are shipped APIs, active tracking, or newly approved Figma visuals.

## What this archive can preserve well

The repository can preserve:

- product goals and mental models;
- design decisions and rationale;
- approved Figma nodes and links;
- Figma Make links and plan status;
- current implementation state;
- prompts worth reusing;
- unresolved questions and next actions;
- links to related chats/docs/repos;
- selected verbatim excerpts that are explicitly copied here.

This is sufficient for a new chat to resume the project with very little context loss.

## What is NOT losslessly available from inside one chat

ChatGPT does not expose this assistant with a supported API/tool that can dump the current conversation's entire raw transcript, including every user turn, every complete assistant answer, every image/file attachment, and all UI-only metadata, directly into GitHub.

Therefore do **not** describe `getinformation-chat-handoff.md` as a byte-for-byte or message-for-message transcript.

For a lossless archival pass, use one of these user-controlled sources:

### Option A — ChatGPT shared conversation link

Create/update a shared conversation link from the current chat and provide that link to the archiving session. A shared conversation can include conversation history and supported uploaded content. Review the share preview before using it as an archive source.

### Option B — ChatGPT account data export

Request a data export from ChatGPT Settings → Data controls → Export data (or the OpenAI Privacy Portal), download the ZIP, and provide the relevant conversation export to the archiving session. The export includes chat history and is the best source for a complete machine-readable archive.

When either source is provided, create a dated raw/sanitized transcript under a future path such as:

`docs/context/transcripts/YYYY-MM-DD-getinformation-chat.md`

Do not commit secrets, private credentials, or unrelated personal/account data from a full account export.

## Recommended refresh rhythm

At meaningful checkpoints (approved visual revision, Make prototype iteration, production implementation milestone):

1. update `getinformation-chat-handoff.md`;
2. update architecture/decision docs when a decision becomes authoritative;
3. add new source links;
4. record the current Make/Figma/GitHub state;
5. keep exploratory changes distinct from approved changes.

A new chat should be able to start with:

> Read `docs/context/getinformation-chat-handoff.md` and the linked authority docs first. Treat them as the current project handoff, then inspect the current Figma/Make/repo state before proposing changes.
