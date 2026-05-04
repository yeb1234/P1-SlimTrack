# SlimTrack 1.1

SlimTrack is a health management web app for weight tracking, nutrition logging, exercise guidance, structured user health data, and report generation.

[中文说明](README_CN.md)

## Features

- Linked profile, weight, BMI, TDEE, calorie target, and prediction chart.
- Chat-based weight updates, including Chinese `jin` handling: `2 jin = 1 kg`.
- Intent checks so phrases about body-weight change are not treated as food logs.
- Common-sense validation for unrealistic body weights and abnormal entries.
- Setup flow with suggested defaults, target-weight prediction, back/cancel actions, and full reset confirmation.
- Standard reports and enhanced custom reports with a 1-minute cache window.
- Report generation is blocked until at least 7 days of records exist.
- Health scoring considers trend, BMI, hydration, protein, fluctuation, and plateau risk.
- Nutrition, product, and exercise suggestions consider user preferences, caution notes, and China-market habits.
- Structured user data APIs for profile, body state, habits, preferences, and health events.

## Run Locally

Install backend dependencies:

```powershell
pip install -r backend/requirements.txt
```

Create backend environment file:

```powershell
Copy-Item backend/.env.example backend/.env
```

Set `LLM_API_KEY` in `backend/.env` if enhanced reports or chat calls should use an LLM provider.

Start backend:

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Start frontend static server from the project root:

```powershell
python -m http.server 8765
```

Open:

```text
http://127.0.0.1:8765/SlimTrack.html
```

## Docker

Run:

```powershell
docker compose up --build
```

Optional LLM variables can be provided from the shell or a local `.env` file used by Docker Compose:

```text
LLM_API_KEY=your_key_here
LLM_BASE_URL=https://token.sensenova.cn/v1
LLM_MODEL=sensenova-6.7-flash-lite
```

Backend health check:

```text
http://127.0.0.1:8000/health
```

The container runs the FastAPI backend and serves the frontend at:

```text
http://127.0.0.1:8000/SlimTrack.html
```

## Structured APIs

```text
GET  /api/v1/users/{user_id}/snapshot
GET  /api/v1/users/{user_id}/profile
PUT  /api/v1/users/profile
GET  /api/v1/users/{user_id}/body-state
PUT  /api/v1/users/body-state
GET  /api/v1/users/{user_id}/habits
PUT  /api/v1/users/habits
POST /api/v1/users/events
POST /api/v1/users/events/batch
GET  /api/v1/users/{user_id}/events
```

## Project Structure

```text
SlimTrack.html                  Frontend entry
SlimTrack_files/app.css         Styles
SlimTrack_files/app.js          Frontend logic
SlimTrack_files/chart.umd.js    Local Chart.js fallback
backend/main.py                 FastAPI backend
backend/agent.py                Health assistant and report generation
backend/user_profiles.py        Profile storage
backend/data_store.py           Structured data storage
backend/config.py               Environment-based LLM config
release_1_1.md                  Release notes
improvements.md                 Product roadmap
encoding_incident.md            Encoding safety notes
```

## Notes

Runtime user data, nutrition logs, event files, local env files, and chat logs are ignored by git.

Nutrition, exercise, and product suggestions are health-management guidance only and do not replace professional medical or nutrition advice.
