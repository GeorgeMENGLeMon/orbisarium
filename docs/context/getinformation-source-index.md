# GetInformation — Context Source Index

Status: active.

Updated: 2026-09-29.

This index points to the source artifacts behind the living handoff. It is intentionally separate from the semantic handoff so a new chat can distinguish current conclusions from historical/source material.

## Current living handoff

- `docs/context/getinformation-chat-handoff.md`

## Repository authority

- `AGENTS.md`
- `docs/architecture/figma-visual-source-of-truth.md`
- `docs/architecture/figma-workbench-alignment.md`
- `docs/architecture/ui-backend-contract-v0.2.md`

## Figma Design

Design file:

https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/01-%E2%80%94-GetInformation-UI

Approved page:

- `07 — Approved Visual Spec`
- page node `70:2`

Canonical visual targets:

- Stream `70:7`
- Library `70:123`
- Approved visual rules `70:242`

Same-page visual reference pack:

- `80:57` — `REFERENCE PACK — LOCAL VISUAL SOURCES — DO NOT EDIT`

## Figma Make

Current Make file:

https://www.figma.com/make/QJGxqb9vxU9NfSg6WIhGLC/High-fidelity-prototype-plan

Purpose:

Interactive UX laboratory between Figma Design and production WebUI.

Current status on 2026-09-29:

- still in Plan stage;
- generated implementation plan exists;
- production prototype has not been built yet;
- Make scaffold `src/App.tsx` is still effectively blank;
- plan still contains the pre-amendment cool-gray palette;
- plan still says the Library Approved frame was not fetched successfully;
- plan still contains questionable factual demo edges between real entities.

Therefore: amend Plan before Build.

Reusable amendment prompt:

- `docs/context/prompts/figma-make-plan-amendment.md`

## Historical ChatGPT design discussion

Previously recorded shared conversation:

https://chatgpt.com/share/6ab90668-3128-83ee-8205-d017adc4097a

This should be treated as historical context, not current authority.

## Exact-transcript archival sources

For message-for-message preservation, use one of:

1. a ChatGPT shared-conversation snapshot reviewed by the user;
2. ChatGPT account data export.

Store imported/sanitized raw transcripts under:

`docs/context/transcripts/YYYY-MM-DD-getinformation-chat.md`

Do not commit unrelated private account data, secrets, credentials, or sensitive exports.


## Design records

- `docs/context/records/2026-09-29-product-feel-diagnosis.md` — full preserved discussion explaining why the prototype still feels unfinished and what mature-product polish requires.
- `docs/design/getinformation-product-feel-v0.3.md` — current V0.3 product-feel / art-direction brief.
