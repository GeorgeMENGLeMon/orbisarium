# Governed Source Universe v2

The v2 source universe separates discovery, identity, quality, capture health, original
documents, profiles, and activation. A large follower count or upvote count is never an
authority score.

## Lifecycle

```text
candidate / probation
-> canonical_verified
-> high_trust_active or specialist_active
-> probation / quarantined / rejected / retired when evidence changes
```

An official source needs canonical ownership evidence. It becomes `high_trust_active` only
after repeated successful captures. Social/private sources remain commentary or interest
priors until cross-validated. Financial specialists need verified identity, transparent
primary-source citations, historical value, information density, and low promotional risk.

Policies live in:

- `config/source-universe-v2.yaml`
- `config/source-quality-policy.yaml`
- `config/profile-policy.yaml`
- `config/capture-policy.yaml`

The v2 seed imports the existing 113-source broad universe, the curated 66-source registry,
and 18 tracked people. Duplicate URLs become identity aliases rather than duplicate sources.
No capture success is fabricated during seeding.

## Original-document storage

Original payloads are immutable and content addressed:

```text
<object-root>/sha256/<2>/<2>/<full-sha>/original.<type>
```

Clean Markdown is a separate representation linked to an explicit `original_version_id`;
the cleaner cannot silently bind old text to whichever capture happens to be latest. It
never overwrites the original. Each clean representation produces stable passage anchors
with offsets, content hashes, and previews. The reader exposes raw content only with a
`RawAccessGrant` that names the principal, purpose, permitted privacy scopes, and permitted
rights bases. Both clean Markdown and raw HTML pass executable-content sanitization.

## Legacy document intake

Dry-run is the default. The source database is read-only and the requested SQLite target is
not changed during dry-run.

```bash
python3 scripts/intake_legacy_source_documents.py \
  --source data/runtime.sqlite \
  --target artifacts/migration/document-intake-preview.sqlite \
  --object-root artifacts/migration/document-intake-objects \
  --dry-run \
  --report artifacts/migration/document-intake-dry-run.json
```

Current local audit on 2026-07-11:

- 4,786 legacy document rows scanned in snapshot
  `0b3c55199785e60956058cedbaf61080bd2f9a7641b08ccc18eb9bd4e0268ef6`;
- 1,365 payload files still resolve on disk;
- 1,356 payload references pass their legacy artifact hash check;
- 768 of those references repeat a canonical URL and content hash already seen in the
  same source snapshot;
- the remaining 588 unique immutable versions belong to 496 canonical documents;
- 3,421 paths no longer resolve and remain explicit backlog records;
- 9 payloads disagree with their legacy artifact hash and remain quarantined;
- 0 parser failures.

Do not apply the nine hash conflicts. Resolve them against a backup or recapture the source.
An apply to a disposable SQLite preview is safe after reviewing the receipt:

```bash
python3 scripts/intake_legacy_source_documents.py \
  --source data/runtime.sqlite \
  --target artifacts/migration/document-intake-preview.sqlite \
  --object-root artifacts/migration/document-intake-objects \
  --apply \
  --report artifacts/migration/document-intake-apply.json
```

For a migrated host, add one or more path rewrites:

```bash
--path-rewrite '/old/repo/root=/new/repo/root'
```

The receipt distinguishes located files, hash-verified payload references, duplicate source
references, canonical documents, and immutable versions. It records paths and hashes, never
payload text, cookies, browser profiles, or credentials.

## Profiles and graph expansion

Person profiles keep verified education/employment and affiliation timelines separate from
unverified bios. They include papers, citations, code, projects, talks, courses, blogs,
collaborators, recent changes, and unresolved gaps. Lab/organization profiles additionally
track programs, people movement, hiring, benchmarks, releases, patents, grants,
partnerships, capex, filings, and resource-allocation signals.

Discovery can expand only through evidenced coauthor, citation, affiliation, maintainer,
invited-talk, lab-member, policy-author, verified-mention, portfolio-company, or advisor
edges. Every discovery has a depth/cost/candidate budget and remains `candidate`; it cannot
activate itself.

`canonical_verified` means ownership is established but capture health is still pending;
it is not included in active collector coverage. Private source refresh is rejected by the
source service on `vps_public` when policy requires `local_hybrid_only` execution.
