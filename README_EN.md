<p align="center">
  <img src="docs/assets/brand/slimtrack-mark.svg" width="84" alt="SlimTrack logo">
</p>

<h1 align="center">SlimTrack</h1>

<p align="center">
  <strong>A self-hosted health management platform for weight, nutrition, sleep and exercise.</strong><br>
  One health assistant · structured health data · tenant isolation · Docker Compose
</p>

<p align="center">
  <a href="README.md">中文主页</a> · <a href="docs/engineering/ARCHITECTURE.md">Architecture</a> · <a href="docs/README.md">Documentation</a>
</p>

![SlimTrack architecture](docs/assets/architecture.svg)

## Overview

SlimTrack brings weight, nutrition, hydration, sleep and exercise records into one workspace and turns them into trends, advice and health reports. The project focuses on the reusable foundation behind the product: structured health data, explicit identity boundaries, caching, rate limits and a reproducible deployment path.

The current release is **1.3.0**. It is a single repository with a static single-page frontend, a FastAPI backend, PostgreSQL and Redis, and a standalone MCP entry point. The default deployment is Docker Compose; it can also share an existing PostgreSQL / Redis instance with another local service.

## Capabilities

- Health overview: weight, goal weight, BMI, TDEE, recommended intake, projection and milestones.
- Daily records: weight, nutrition, water, sleep, exercise, body state and preferences.
- Health assistant: profile-aware chat, exercise advice and personalized reports.
- Structured APIs: snapshots, profile, body state, habits, dietary preferences and event streams.
- Multi-tenant security: JWT authentication, server-derived identity, PostgreSQL RLS and audit logs.
- MCP integration: business tools, resources and prompts for Claude Desktop, Codex and IDE agents.
- Operations: rate limits, a bounded 2+32 report queue, a per-tenant daily LLM call quota, structured logs and read-only probes.
- Cache and degradation: in-process L1 plus Redis L2; the app falls back to single-node mode if Redis is unavailable.

## Screens

These screenshots come from the running local Docker Compose stack (admin demo data, 2026-11-27).

<p align="center">
  <img src="docs/assets/screenshots/dashboard.png" width="100%" alt="Health overview">
</p>

<p align="center">
  <img src="docs/assets/screenshots/report.png" width="49%" alt="Health report">
  <img src="docs/assets/screenshots/sleep.png" width="49%" alt="Sleep tracking">
</p>

<p align="center">
  <img src="docs/assets/screenshots/chat.png" width="72%" alt="Health assistant panel">
</p>

## Architecture

The browser talks only to the Nginx entry point. Static assets and API calls share the same origin; the backend is not published directly.

| Layer | Component | Responsibility |
|---|---|---|
| Edge | `slimtrack-web` (Nginx) | Static assets, same-origin proxy and request-body limit; rate limits and security headers live in the app middleware |
| Application | `slimtrack-mcp` (FastAPI) | Auth, health APIs, assistant and report jobs, MCP tools, audit and quotas |
| Data | PostgreSQL | Profiles, event streams, conversations, audit records and migration state |
| Cache | Redis | L1/L2 cache, distributed limits, JWT denylist and quota cache |
| External | LLM provider | Chat, exercise advice and health reports |
| Operations | `slimtrack-monitor` | Read-only `/health`, `/ready` and `/metrics` |

See [docs/engineering/ARCHITECTURE.md](docs/engineering/ARCHITECTURE.md) for request flows, data model and design trade-offs.

## Stack

- Frontend: single-page HTML / CSS / JavaScript, Chart.js, same-origin API calls.
- Backend: Python 3.11, FastAPI, Pydantic, SQLModel / SQLAlchemy, psycopg.
- Data: PostgreSQL 16, JSONB, row-level security, Alembic migrations.
- Cache: Redis 7, TTL + LRU, singleflight, sliding-window rate limits.
- AI: OpenAI-compatible LLM API, MCP stdio server, structured report jobs.
- Deployment: Docker Compose, Nginx, health checks, structured logs.

## Quick start

Prerequisites: Docker Desktop / Docker Engine and Docker Compose v2.

```bash
git clone git@github.com:yeb1234/P1-SlimTrack.git
cd P1-SlimTrack
cp .env.example .env
```

Fill in at least:

- `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` — optional for startup; AI routes return 503 without a key.
- `JWT_SECRET` — replace before any shared deployment.
- `POSTGRES_PASSWORD`, `APP_DB_PASSWORD`, `REDIS_PASSWORD` — use three different strong values.
- `ADMIN_TOKEN` — leave empty to keep admin routes disabled.

```bash
docker compose up -d --build
```

On Windows, double-click `start_all.bat` in the repo root: it starts Docker Desktop, runs compose, waits for `/ready` and the web entry, then opens the browser.

Open:

- Web workspace: <http://127.0.0.1:12301/>
- API health: <http://127.0.0.1:12401/health>
- Readiness: <http://127.0.0.1:12401/ready>
- Monitor: <http://127.0.0.1:12701/health>

### Ports

| Service | Container | Host port | Default bind |
|---|---|---:|---|
| Web | `slimtrack-web` | `12301` | `0.0.0.0` |
| API | `slimtrack-mcp` | `12401` | `127.0.0.1` |
| PostgreSQL | `slimtrack-pg` | `12501` | `127.0.0.1` |
| Redis | `slimtrack-redis` | `12601` | `127.0.0.1` |
| Monitor | `slimtrack-monitor` | `12701` | `127.0.0.1` |

Only the web entry is LAN-visible by default. Data, API and probe ports stay on loopback for debugging. Change them only for an explicitly authorized demo, never for a public deployment.

## Shared PostgreSQL / Redis

The default compose file starts its own PostgreSQL and Redis. To join an existing shared data plane on the same host:

```bash
cp .env.shared.example .env.shared
# Fill P1_DB_PASSWORD, P1_APP_PASSWORD and SHARED_REDIS_PASSWORD
docker compose --project-directory . --env-file .env.shared -f deploy/compose/docker-compose.shared.yml up -d --build
```

In shared mode, P1 uses `db_p1` on `shared-postgres` and Redis DB 0. The original compose file remains available for rollback. See [docs/engineering/SHARED_DB_CUTOVER.md](docs/engineering/SHARED_DB_CUTOVER.md).

## Data and storage

- `STORAGE_BACKEND=postgres` by default; business code goes through the storage abstraction.
- Profiles use JSONB; events, conversations and audit records use dedicated tables.
- The application uses the least-privileged `slimtrack_app` role; DDL uses the owner connection. RLS backs tenant isolation at the database layer.
- `/ready` reports the database role, RLS state and Redis L2 status.
- Local databases, SQLite files, vector indexes, model snapshots and backups are not committed. Only migrations, seed data and reproducible configuration live in Git.

See [docs/engineering/DATABASE_AND_CACHE.md](docs/engineering/DATABASE_AND_CACHE.md) for the design decisions and migration notes.

## Tests

```bash
docker exec slimtrack-mcp python run_tests.py
docker exec slimtrack-mcp python run_tests.py --llm
```

Or use the isolated test stack:

```bash
docker compose --project-directory . -f deploy/compose/docker-compose.test.yml up -d --build
docker compose --project-directory . -f deploy/compose/docker-compose.test.yml exec test-app python run_tests.py
docker compose --project-directory . -f deploy/compose/docker-compose.test.yml down -v
```

## Repository layout

```text
SlimTrack.html             single-page frontend entry
SlimTrack_files/           frontend styles, scripts and local Chart.js
backend/                   FastAPI app: agent, api, core, db, domain, MCP
  agent/                   chat, HITL, reports, web search, tracing
  api/                     v1/v2, admin, devices, kanban routes
  core/                    config, auth, security, quotas, logging, cache
  db/                      storage abstraction, PostgreSQL/RLS, Alembic
  domain/                  food/exercise data, weather, scenarios, content
  tests/                   tests grouped by layer, plus fixtures
  eval/                    offline eval cases, runner and acceptance probes
logs/                      runtime logs
content/                   versioned prompts, copy and fixed messages
deploy/nginx/              web and monitor configuration
deploy/compose/            test/shared/prod compose variants
scripts/                   migration, benchmark and demo-data utilities
docs/engineering/          architecture, API, data, deployment and operations
docs/qa/                   performance and acceptance records
docs/releases/             version notes and delivery history
docs/retrospectives/       pitfalls, incidents and engineering retrospectives
docs/assets/               README diagrams, brand mark and screenshots
docs/deploy/               deployment guide and desktop/mobile previews
docker-compose.yml         default full stack (web, API, PG, Redis, monitor)
start_all.bat              one-click frontend + backend startup
start_mcp.bat              MCP stdio entry
```

Only product source, public documentation, configuration templates and test assets are tracked. Private demo material, recordings, old prototypes, logs, database snapshots and vector indexes stay local and are ignored.

## API and MCP

Core routes include `/health`, `/ready`, `/version`, `/chat`, `/ai-health-report`, `/exercise-advice`, `/nutrition-log`, `/sleep-log`, `/api/v1/users/{user_id}/snapshot`, `/api/v2/profile` and `/api/v2/events`.

See [docs/engineering/mcp-tools.md](docs/engineering/mcp-tools.md), [docs/engineering/DEVICE_API.md](docs/engineering/DEVICE_API.md) and [docs/engineering/MULTI_TENANT.md](docs/engineering/MULTI_TENANT.md) for details.

## Documentation

Architecture · [docs/engineering/ARCHITECTURE.md](docs/engineering/ARCHITECTURE.md)<br>
Doc map · [docs/README.md](docs/README.md)<br>
Pitfalls · [docs/retrospectives/PITFALLS.md](docs/retrospectives/PITFALLS.md)<br>
Database and cache · [docs/engineering/DATABASE_AND_CACHE.md](docs/engineering/DATABASE_AND_CACHE.md)<br>
Performance · [docs/qa/PERFORMANCE.md](docs/qa/PERFORMANCE.md)<br>
Logging · [docs/engineering/LOGGING.md](docs/engineering/LOGGING.md)<br>
Migrations · [docs/engineering/MIGRATIONS.md](docs/engineering/MIGRATIONS.md)<br>
Ports and trust boundaries · [docs/engineering/PORTS_AND_TRUST_DOMAIN.md](docs/engineering/PORTS_AND_TRUST_DOMAIN.md)<br>
Shared data plane · [docs/engineering/SHARED_DB_CUTOVER.md](docs/engineering/SHARED_DB_CUTOVER.md)<br>
Releases · [docs/releases/](docs/releases/)<br>
Roadmap · [docs/engineering/ROADMAP.md](docs/engineering/ROADMAP.md)

## Note

SlimTrack is self-hosted and intended for individuals or small teams running it in a local or private environment. No open-source license has been declared. Replace every example secret, disable demo accounts, restrict database and cache ports, and handle health data according to the applicable compliance requirements before production use.
