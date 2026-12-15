# VPS PostgreSQL Primary State

GetInformation now keeps SQLite run capsules as the execution workspace and mirrors completed capsules into PostgreSQL when `GETINFO_DATABASE_URL` is configured.

## Runtime model

```text
contract run
-> run.sqlite capsule
-> optional runtime.sqlite continuity layer
-> optional PostgreSQL primary mirror
```

This avoids rewriting every collector for two database drivers while still making VPS PostgreSQL the long-lived query/store layer.

## Enable on VPS

Keep PostgreSQL private. Do not expose port 5432 publicly.

```bash
sudo apt update
sudo apt install -y postgresql postgresql-client
sudo -u postgres createuser getinfo --pwprompt
sudo -u postgres createdb getinformation -O getinfo
```

Add the connection URL to the protected runtime env file:

```bash
sudo install -d -m 700 /opt/getinformation/secrets/env
sudo nano /opt/getinformation/secrets/env/getinformation.env
```

Use this shape:

```bash
GETINFO_DATABASE_URL="postgresql://getinfo:<password>@127.0.0.1:5432/getinformation"
```

Never commit this file or copy it into artifacts.

## Initialize schema

```bash
cd /opt/getinformation/repo
. .venv/bin/activate
python scripts/init_runtime_db.py --profile vps_public
```

Every later contract run will also attempt schema initialization before mirroring.

## Verify from local Mac

Open an SSH tunnel:

```bash
ssh -N -L 15432:127.0.0.1:5432 info
```

Then query with psql:

```bash
psql "postgresql://getinfo:<password>@127.0.0.1:15432/getinformation" -c "select count(*) from runs;"
```

SQLTools should use:

```text
Driver: PostgreSQL
Host: 127.0.0.1
Port: 15432
Database: getinformation
User: getinfo
```

## Trace evidence

Successful contract runs write these trace events:

- `postgres.schema_initialized`
- `postgres.mirrored`

WebUI payload exposes:

- `database.primary`
- `database.postgresConfigured`
- `database.access`

## Fallback behavior

If `GETINFO_DATABASE_URL` is missing, runs continue with SQLite capsules and runtime state DB only.

If `psycopg` is missing, the mirror step records `skipped_missing_psycopg`; install the postgres extra:

```bash
pip install -e ".[postgres]"
```
