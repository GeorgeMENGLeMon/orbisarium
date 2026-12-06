# GetInformation — Conversation Preservation Strategy

Status: active.

Updated: 2026-09-29.

## Goal

Allow a fresh ChatGPT chat, Work session, or collaborator to resume the GetInformation project with minimal context loss even when the original chat reaches its context limit.

## Two layers

### 1. Semantic handoff

`getinformation-chat-handoff.md`

This is the fast-loading, high-fidelity project memory:

- what the product is;
- current decisions;
- why decisions were made;
- Figma/Make/GitHub authority;
- current blockers;
- exact next steps.

It should be refreshed at meaningful checkpoints.

### 2. Raw transcript archive

For complete message-for-message preservation, use a user-controlled ChatGPT shared-conversation snapshot or account data export.

A raw archive should preserve:

- every user message;
- every complete assistant answer;
- links;
- prompts;
- attachment references where exportable.

Suggested path:

`docs/context/transcripts/YYYY-MM-DD-getinformation-chat.md`

The raw transcript is history. The semantic handoff is the current operational truth.

## Refresh protocol

At each significant checkpoint:

1. update `getinformation-chat-handoff.md`;
2. update `getinformation-source-index.md`;
3. store reusable prompts under `docs/context/prompts/`;
4. update architecture/decision docs only when exploratory ideas become approved;
5. record Figma Design node IDs and Make URL/state;
6. if a new transcript export is available, add a dated transcript without overwriting earlier history.

## New-chat boot sequence

A new chat should begin with:

> We are continuing the GetInformation project. First read `docs/context/getinformation-chat-handoff.md`, then `docs/context/getinformation-source-index.md`, `docs/architecture/figma-visual-source-of-truth.md`, `docs/architecture/figma-workbench-alignment.md`, and sections 19–24 of `docs/architecture/ui-backend-contract-v0.2.md`. Inspect the current Figma Design and Figma Make state before proposing changes. Do not restart the product from scratch.

