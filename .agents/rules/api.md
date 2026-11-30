# API Rules (FastAPI)

- Group endpoints by domain under `backend/app/api/`: `catalog`, `jobs`, `documents`, `exports`, `chat`, `dashboard`.
- Use Pydantic models in `backend/app/models/schemas.py` for request/response contracts.
- Protect admin/mutation endpoints with `require_admin_token` (`X-Admin-Token` header configured via `ADMIN_TOKEN` in `.env`).
- Return clear, actionable Vietnamese error messages with accurate HTTP status codes (`400`, `401`, `404`, `422`, `500`).
- Keep `/api/health` lightweight and unauthenticated for readiness checks.
