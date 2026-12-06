# Runtime Context Isolation

GetInformation treats production, development, tests, and portable capsules as separate security
domains. A `RuntimeContext` is resolved once at an application entry point and injected into the
contract runner. Libraries do not discover `.env` files or production paths while they are imported.

## Environments

| Environment | Purpose | Database policy | Path policy |
| --- | --- | --- | --- |
| `production` | VPS public runtime | configured PostgreSQL plus runtime capsule | explicit runtime profile |
| `development` | local public development | optional local database | local profile paths |
| `test` | deterministic automated tests | none by default; only local, `.test`, or test-named DB | every mutable path under `GETINFO_TEST_ROOT` |
| `capsule` | replay/import of a portable run | no inherited production DB | explicit `GETINFO_CAPSULE_PATH` |

The context carries the resolved data, artifact, report, runtime-state, and capsule paths. It records
only `databaseConfigured=true/false` in traces; database URLs and credentials are never serialized.

## Entry-Point Rule

`scripts/run_contract.py` is allowed to load a protected env file because it is an explicit
application entry point. It then creates a `RuntimeContext` and injects it into `run_contract`.
`getinfo.intelligence.ai_agents` never scans env files on import or during provider selection.
Systemd continues to load `/opt/getinformation/secrets/env/getinformation.env` using
`EnvironmentFile` before Python starts.

## Test Isolation

`tests/conftest.py` sets `GETINFO_ENV=test` and a unique `GETINFO_TEST_ROOT` for every test. Test
contexts fail closed when:

- `GETINFO_DATABASE_URL` is not a test-named local/Unix-socket database or a reserved `.test` host
- a capsule replay inherits any database URL
- a mutable path escapes the isolated runtime root
- a test tries to reuse `/opt/getinformation`
- runtime state or capsule paths overlap the repository
- a dynamic agent tries to probe real `gcloud` or `codex` CLIs without the provider test explicitly setting `GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES=1`

Tests that need a database must use `GETINFO_TEST_DATABASE_URL` and a disposable database. Tests
that need private-source capability may select the `local_dev` capability profile, while the context
still rewrites all mutable paths into the isolated test root.

## Trace Contract

Every run writes a `runtime.context` event before creating the capsule. The event includes:

- environment and profile name
- data, artifact, report, and runtime-state paths
- whether a database is configured

It contains no API key, cookie, env-file contents, database URL, or browser profile data.
