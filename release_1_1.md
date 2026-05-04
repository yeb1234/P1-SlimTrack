# SlimTrack 1.1 Release Notes

Release date: 2026-05-04

## Highlights

- Promoted the project to the SlimTrack 1.1 formal build.
- Split the original large HTML into `SlimTrack.html`, `SlimTrack_files/app.css`, and `SlimTrack_files/app.js`.
- Removed public demo-loading entry points and removed demo-specific prompt branches from the formal build.
- Moved LLM credentials to environment variables and added `backend/.env.example`.
- Added Docker packaging with `Dockerfile`, `docker-compose.yml`, and `.dockerignore`.
- Added structured user data APIs for profile, body state, habits, and health events.

## Product Changes

- Corrected Chinese weight-unit parsing: `2 jin = 1 kg`.
- Improved chat intent classification so body-weight changes are not mistaken for food intake.
- Added common-sense checks for implausible body weights and abnormal changes.
- Improved setup/reset flow, including cancel/back behavior, full reset confirmation, and target-weight prediction.
- Added a 7-day minimum data requirement before report generation.
- Added one-minute enhanced-report caching for the current build.
- Improved health scoring for plateau and poor-execution cases.
- Personalized nutrition, exercise, and product suggestions with user preferences and caution notes.

## Engineering Changes

- Added structured backend endpoints:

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

- Frontend actions sync structured events when the backend is available.
- Runtime user data and local secrets are excluded from git.
- Chat logs and temporary recovery materials were removed from the release package.

## Verification

- JavaScript syntax check.
- Python backend compile check.
- Backend health check.
- Static frontend resource check.
- Structured API smoke test.

## Known Notes

- The frontend is still a static web app that talks to the FastAPI backend directly.
- The app remains a single-assistant product; future multi-agent orchestration is intentionally left out of 1.1.
- RAG, website knowledge base ingestion, and multimodal brochure-level report generation remain future roadmap items.
