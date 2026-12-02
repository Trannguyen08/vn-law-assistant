# Frontend Rules (React / Vite / TypeScript / TailwindCSS)

- Keep all user-facing labels, navigation, tables, and error messages in clear, natural Vietnamese.
- Centralize backend API calls in `frontend/src/api/client.ts` (including `X-Admin-Token` header for admin routes).
- Keep Admin Portal (`/admin/*`) and Public Legal Chatbox (`/`) cleanly separated in `frontend/src/pages/`.
- Ensure TypeScript strictness: `npx tsc --noEmit` and `npm run build` must pass with zero errors.
- Chatbox UI must display clickable citations (law title, Điều/Khoản, source link), sample suggested questions, an empty-index prompt linking to `/admin`, and the reference-only legal disclaimer.
