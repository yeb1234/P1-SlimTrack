# SlimTrack 1.2

SlimTrack is a health management application built around a single health assistant, structured user health data APIs, MCP server integration, sleep tracking, dual report generation, and curated demo scenarios. It is designed for weight management, nutrition, sleep, and exercise guidance, reusable user health profiles, and product demos.

[中文说明](README_CN.md)

## Capabilities

- Links weight, target weight, BMI, TDEE, recommended intake, and prediction charts.
- Supports weight units including `kg`, `公斤`, `千克`, and `斤`; `2斤 = 1kg`.
- Recognizes weight-change phrases in chat, such as “增了两斤”, “瘦一斤半”, and “掉了两斤肉”.
- Adds food-logging intent detection, so phrases like “掉了两斤肉” are not misclassified as nutrition records.
- Adds common-sense checks for extreme human body weights and abnormal short-term changes.
- Setup flow supports recommended placeholders, target-weight prediction, cancel/back behavior, reset confirmation, and full data clearing.
- Demo1 shows a successful fat-loss journey; Demo2 shows a two-month plateau with lower scoring and execution-gap analysis.
- Report generation supports enhanced custom reports and standard rule-based reports.
- Report generation is blocked when the user has fewer than 7 days of data, with guidance to keep logging.
- Enhanced reports use a cache; the demo TTL is 1 minute, while production can use 12 hours.
- Health scoring considers trend, BMI, hydration, protein, fluctuation, and plateau status.
- Nutrition, exercise, and product recommendations are adapted for Chinese consumers while retaining appeal from overseas meal-replacement and nutrition products.
- Backend exposes structured user profile, body state, habits, preferences, and health event APIs for later product reuse.
- Key frontend actions now sync into structured events when the backend is available, including profile updates, weight changes, nutrition/water logs, demo loads, and report generation.

## Main Files

```text
SlimTrack.html                  Frontend single-page app (static, served by the web container)
SlimTrack_files/app.css         Extracted frontend styles
SlimTrack_files/app.js          Extracted frontend application logic
SlimTrack_files/chart.umd.js    Local Chart.js fallback
backend/main.py                 FastAPI API entry (auth + business; container-internal port 8001)
backend/agent.py                Health assistant and report-generation logic
backend/user_profiles.py        User profile business layer (storage abstraction + cache)
backend/data_store.py           Structured data API layer (events/snapshot, cached)
backend/storage/                Storage abstraction: base / file(migration) / postgres
backend/cache/                  L1 TTL+LRU / Redis L2 / singleflight / startup warmup
backend/auth.py                 JWT + PBKDF2 + identity storage (via storage abstraction)
backend/api_v2.py               v2 multi-tenant authed API (interview focus)
backend/security.py             Rate limiting / security headers / audit log
backend/config.py               Backend config (LLM / DB / Redis / cache)
backend/mcp_server/             MCP server v2 (resources / tools / prompts)
scripts/migrate_to_pg.py         file(JSON+SQLite) → PostgreSQL migration script
tests/                           Storage/cache/PG/auth/security/end-to-end tests
slimtrack_mcp.py                MCP server standalone entry point
docs/PORTS_AND_TRUST_DOMAIN.md  Port table, edge/data trust domains and access boundaries
start_backend.bat               One-click backend startup script
start_mcp.bat                   One-click MCP server startup script
docs/                           Work log and document index
release_1_2.md                  Latest release notes
improvements.md                 Next-stage product roadmap
encoding_incident.md            Encoding incident notes and safe-editing rules
README_CN.md                    Chinese README
```

## Local Run

Recommended path — Docker Compose brings up the whole stack (web + API + PostgreSQL + Redis + monitor probe):

```bash
docker compose up -d --build
```

Open the UI from the web entry (single origin, same-origin proxy to the API). On this machine use `127.0.0.1`; on the LAN use the host's LAN IP:

```text
http://<LAN-IP>:12301/
```

The API can also be reached directly on its published host port for debugging:

```text
http://<LAN-IP>:12401/
```

To run the API alone for backend debugging (requires an available PG and Redis; see `backend/.env.example`):

```powershell
python -m uvicorn backend.main:app --host 0.0.0.0 --port 12401
```

> Under Compose the API process listens on container-internal port `8001`; only the host mapping changes. The web container serves the static page and proxies same-origin relative paths to the API — the backend no longer hosts the frontend on a single combined port.

### Port allocation (P1, business stack, LAN demo)

Host ports follow the frozen topology below. Container-internal ports stay standard; all five host ports are published on `0.0.0.0` and reachable from the host and the LAN under the demo authorization.

| Service | Container | Host port | Container port | Binding / scope |
|---|---|---|---|---|
| Web (nginx static entry + same-origin proxy) | `slimtrack-web` | 12301 | 80 | `0.0.0.0`, edge — host/LAN UI entry |
| API (FastAPI) | `slimtrack-mcp` | 12401 | 8001 | `0.0.0.0`, edge — independently reachable; credentials still required |
| PostgreSQL | `slimtrack-pg` | 12501 | 5432 | `0.0.0.0`, data network; protected by strong passwords |
| Redis | `slimtrack-redis` | 12601 | 6379 | `0.0.0.0`, data network; protected by `requirepass` |
| Monitor read-only probe | `slimtrack-monitor` | 12701 | 80 | `0.0.0.0`, edge; GET/HEAD only, no admin write forwarding |

Isolated test stack (does not occupy business ports; tail `91`):

| Service | Host port | Container port |
|---|---|---|
| Test web | 12391 | 80 |
| Test app | 12491 | 8001 |
| Test PostgreSQL | 12591 | 5432 |
| Test Redis | 12691 | 6379 |

### Trust domains

- `edge` network: `slimtrack-web`, `slimtrack-mcp`, `slimtrack-monitor` — the entry layer.
- `data` network: `slimtrack-mcp`, `slimtrack-pg`, `slimtrack-redis`. In this Docker Desktop demo it is a private bridge **without `internal: true`**, because `internal` networks do not publish host ports here and the demo needs `12501` / `12601` reachable. Production / cloud restores `internal: true` and stops publishing database, cache, and probe ports.
- This LAN demo opens the network boundary on purpose; access control is enforced at the application and credential layer, not by hiding ports:
  - The web container only serves static files and same-origin forwarding; the API enforces JWT / admin-token auth, and a direct `12401` call still needs credentials to read or write business data.
  - PostgreSQL uses strong passwords (separate strong passwords for superuser and app role); connections without credentials are rejected.
  - Redis enables `requirepass`; passwordless access gets `NOAUTH` rejected.
  - The monitor probe is read-only (`GET/HEAD` on `/health`, `/ready`, `/metrics`) and does not forward admin write endpoints.
- **This five-port open layout is for local / LAN demo only, not production.** Production (or a future cloud version) must move the data layer back to a private network, stop publishing the data and probe ports, and expose only the web entry.

Full port table, trust-domain diagram, expected unauthorized-access results, and minimal verification commands: [docs/PORTS_AND_TRUST_DOMAIN.md](docs/PORTS_AND_TRUST_DOMAIN.md).

For MCP integration with Claude Desktop or Codex, also run:

```text
start_mcp.bat
```

## Demo Path

Open:

```text
Profile -> Data Backup and Restore
```

Available demos:

- Demo1: successful weight-loss case.
- Demo2: plateau case with lower score and restart-plan analysis.

Suggested demo prompts:

```text
根据我这几个月的数据，帮我总结为什么瘦下来了
为什么我两个月没怎么瘦
今天体重增了两斤，帮我判断要不要担心
我掉了两斤肉
给我一份下周继续减脂的饮食和运动安排
生成一份健康报告看看问题在哪里
```

## Structured APIs

The frontend calls these through same-origin relative paths via the web entry (`12301`); the API is also directly reachable on `12401`.

```text
GET  /                                    Frontend page (web container)
GET  /health                              Backend health check
POST /chat                                AI chat
POST /ai-health-report                    AI health report
POST /exercise-advice                     Exercise recommendations
POST /recommend-weight                    Weight recommendation
POST /nutrition-log                       Log a meal
GET  /nutrition-summary                   Daily nutrition summary
POST /sleep-log                           Log sleep
GET  /sleep-summary                       Sleep summary
GET  /profile/{user_id}                   Get user profile
POST /profile                             Save user profile
POST /sync-metrics                        Sync metrics from frontend
GET  /api/v1/users/{user_id}/snapshot     User snapshot
GET  /api/v1/users/{user_id}/profile      Profile (RESTful)
PUT  /api/v1/users/profile                Update profile (RESTful)
GET  /api/v1/users/{user_id}/body-state   Body state
PUT  /api/v1/users/body-state             Update body state
GET  /api/v1/users/{user_id}/habits       Habits
PUT  /api/v1/users/habits                 Update habits
GET  /api/v1/users/{user_id}/dietary-preferences  Dietary preferences
PUT  /api/v1/users/dietary-preferences    Update dietary preferences
POST /api/v1/users/food-dislike           Add food dislike
DELETE /api/v1/users/food-dislike/{food}  Remove food dislike
POST /api/v1/users/events                 Create event
POST /api/v1/users/events/batch           Batch create events
GET  /api/v1/users/{user_id}/events       List events
```

## MCP Server

SlimTrack exposes 28 tools via MCP (Model Context Protocol) for integration with Claude Desktop, Codex Desktop, and other MCP-compatible agents. See [MCP tools reference](docs/mcp-tools.md) for details.

## Documents

- [Chinese README](README_CN.md)
- [Ports and trust domains](docs/PORTS_AND_TRUST_DOMAIN.md)
- [Document index](docs/README.md)
- [Future cloud plan (not executed)](docs/DEPLOY_TENCENT_CLOUD.md)
- [1.2 release notes](release_1_2.md)
- [MCP tools reference](docs/mcp-tools.md)
- [Next-stage roadmap](improvements.md)
- [Encoding incident notes](encoding_incident.md)
- [Chat log](docs/chat_log_2026-05-04.md)

## Product Direction

SlimTrack should not rush into a multi-agent architecture yet. The higher-priority foundation is a stable user health profile, event stream, and current-state projection. Once that data layer is solid, it can support an app, mini program, coach dashboard, CRM, weekly health report, RAG knowledge base, or future multi-agent workflow.

## Engineering Notes

The frontend has been split from the original large single-file HTML into a smaller HTML shell plus external `app.css` and `app.js` files. This keeps visual structure unchanged while reducing the risk of whole-file encoding damage during future edits.

The `slimtrack-web` container (nginx) serves the static frontend and proxies same-origin relative paths to the `slimtrack-mcp` API container. Frontend API calls use relative paths, so everything works from the `12301` origin; no page changes and no CORS configuration are required.

## Disclaimer

Nutrition, exercise, and product recommendations are for health-management guidance only and do not replace professional medical or nutrition advice. Meal-replacement, supplement, and food recommendations should be framed as scenario-fit, meal substitution, or gap-filling suggestions, not as treatment, rapid weight-loss, or direct fat-burning claims.
