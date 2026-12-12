# Security Rules

- Never hardcode API keys, tokens, or credentials in code, tests, or documentation.
- Keep `.env` local and gitignored; commit only `.env.example` with blank or non-sensitive placeholder values.
- Mask `ANTHROPIC_API_KEY` and `ADMIN_TOKEN` in API responses and UI settings views.
- Protect Admin API routes with `require_admin_token` (`X-Admin-Token`).
- Validate export filenames and file paths before serving downloads from `data/exports/` to prevent path traversal.
- If any real secret/token is detected in tracked files, stop immediately and alert the user.
