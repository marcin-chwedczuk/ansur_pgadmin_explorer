# ANSUR Anthropometric DB

Initial scaffold for running PostgreSQL and pgAdmin with Docker Compose.

## Prerequisites

- Docker
- Docker Compose (v2)

## Repository Structure

- `docker/compose.yml`: PostgreSQL + pgAdmin stack
- `docker/postgres/init/`: optional SQL init scripts executed on first DB initialization
- `docker/pgadmin/servers.json`: preloaded pgAdmin server connection(s)
- `data/raw/`: place raw CSV datasets here (ignored by default)
- `tools/seed/`: seeding scripts (to be added next)

## Quick Start

1. Create environment file:

```bash
cp .env.example .env
```

2. Start services:

```bash
docker compose -f docker/compose.yml up -d
```

3. Verify status:

```bash
docker compose -f docker/compose.yml ps
```

## Access

- PostgreSQL:
  - Host: `localhost`
  - Port: value of `POSTGRES_PORT` (default `5432`)
  - DB/User: from `.env`
  - Auth mode: `trust` (no DB password required)

- pgAdmin:
  - URL: `http://localhost:5050` (or `PGADMIN_PORT`)
  - Login: `PGADMIN_DEFAULT_EMAIL` / `PGADMIN_DEFAULT_PASSWORD`
  - Preloaded server: `ansur-local` (host `postgres`, user `ansur`, db `ansur`)

## pgAdmin Connection Preload

The repo mounts `docker/pgadmin/servers.json` into pgAdmin, so the Postgres server appears automatically on first initialization.

Notes:

- If pgAdmin volume already exists, restart with volume reset to re-import:

```bash
docker compose -f docker/compose.yml down -v
docker compose -f docker/compose.yml up -d
```

- Postgres runs with `POSTGRES_HOST_AUTH_METHOD=trust` for local convenience.
- This setup is intentionally insecure and should only be used on local/dev machines.
- If you change DB name/user in `.env`, update `docker/pgadmin/servers.json` to match.

## Stop Services

```bash
docker compose -f docker/compose.yml down
```

To remove volumes as well:

```bash
docker compose -f docker/compose.yml down -v
```
