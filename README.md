# ANSUR Anthropometric DB

Initial scaffold for running PostgreSQL and pgAdmin with Docker Compose.

## Prerequisites

- Docker
- Docker Compose (v2)

## Repository Structure

- `docker/compose.yml`: PostgreSQL + pgAdmin stack
- `docker/postgres/init/`: optional SQL init scripts executed on first DB initialization
- `docker/pgadmin/servers.json`: preloaded pgAdmin server connection(s)
- `docker/seed/`: seeder container build files
- `data/raw/`: raw full datasets (`.csv.gz`)
- `data/sample/`: small test datasets (`header + 200 rows`)
- `tools/seed/`: seeding script + dataset mapping config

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

## Seed Data (Containerized)

The repository includes a Python seeder run from a dedicated Docker service (`seed` profile). It is not started by default.

- Script: `tools/seed/seed.py`
- Config: `tools/seed/datasets.sample.yml`
- ANSUR rename mapping: `tools/seed/mappings/ansur_ii_columns.yml`
- Default input for the compose seed service: `data/sample/`

Run seeding for sample datasets:

```bash
docker compose -f docker/compose.yml --profile seed run --rm seed
```

What it does:

- Drops target tables (default behavior)
- Recreates table schema from CSV headers
- Loads rows from `.csv` or `.csv.gz`
- For configured anthropometric measurements, creates:
  - `<column>` (raw numeric source value)
  - `<column>_cm`
  - `<column>_in`

### NHANES Naming Policy

For NHANES datasets, coded column names are remapped to descriptive snake_case names in config.
Examples:

- `RIAGENDR` -> `sex_code`
- `RIDRETH3` -> `race_ethnicity_code`
- `RIDAGEYR` -> `age_years`
- `BMXHT` -> `stature_mm`
- `BMXWAIST` -> `waist_circumference_mm`
- `combinedWeight` -> `combined_weight_4yr`

Current NHANES unit handling in this repo:

- `stature_mm` and `waist_circumference_mm` are treated as millimeters and also expanded to `_cm` and `_in`.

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
