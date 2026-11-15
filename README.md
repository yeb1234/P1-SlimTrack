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
SlimTrack.html                  Frontend single-page app
SlimTrack_files/app.css         Extracted frontend styles
SlimTrack_files/app.js          Extracted frontend application logic
SlimTrack_files/chart.umd.js    Local Chart.js fallback
backend/main.py                 FastAPI backend entry (serves frontend + API)
backend/agent.py                Health assistant and report-generation logic
backend/user_profiles.py        User profile JSON storage
backend/data_store.py           Structured data API storage layer
backend/config.py               Backend LLM configuration
backend/mcp_server/             MCP server v2 (resources / tools / prompts)
slimtrack_mcp.py                MCP server standalone entry point
start_backend.bat               One-click backend startup script
start_mcp.bat                   One-click MCP server startup script
docs/                           Work log and document index
release_1_2.md                  Latest release notes
improvements.md                 Next-stage product roadmap
encoding_incident.md            Encoding incident notes and safe-editing rules
README_CN.md                    Chinese README
```

## Local Run

Option 1 — double-click:

```text
start_backend.bat
```

Option 2 — manual:

```powershell
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8001
```

Open:

```text
http://127.0.0.1:8001/
```

The backend serves both the API and the frontend page on the same port.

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

```text
GET  /                                    Frontend page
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

SlimTrack exposes 18 tools via MCP (Model Context Protocol) for integration with Claude Desktop, Codex Desktop, and other MCP-compatible agents. See [MCP tools reference](docs/mcp-tools.md) for details.

## Documents

- [Chinese README](README_CN.md)
- [Document index](docs/README.md)
- [1.2 release notes](release_1_2.md)
- [MCP tools reference](docs/mcp-tools.md)
- [Next-stage roadmap](improvements.md)
- [Encoding incident notes](encoding_incident.md)
- [Chat log](docs/chat_log_2026-05-04.md)

## Product Direction

SlimTrack should not rush into a multi-agent architecture yet. The higher-priority foundation is a stable user health profile, event stream, and current-state projection. Once that data layer is solid, it can support an app, mini program, coach dashboard, CRM, weekly health report, RAG knowledge base, or future multi-agent workflow.

## Engineering Notes

The frontend has been split from the original large single-file HTML into a smaller HTML shell plus external `app.css` and `app.js` files. This keeps visual structure unchanged while reducing the risk of whole-file encoding damage during future edits.

The backend serves the frontend page directly on port 8001 — no separate static file server needed. Frontend API calls use relative paths, so everything works from a single origin.

## Disclaimer

Nutrition, exercise, and product recommendations are for health-management guidance only and do not replace professional medical or nutrition advice. Meal-replacement, supplement, and food recommendations should be framed as scenario-fit, meal substitution, or gap-filling suggestions, not as treatment, rapid weight-loss, or direct fat-burning claims.
