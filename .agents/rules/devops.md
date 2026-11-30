# DevOps & CI Rules

- Local & containerized execution is defined in `docker-compose.yml` (`backend` + `frontend`), `Makefile`, and `run.sh`.
- GitHub Actions CI is defined in `.github/workflows/ci.yml`:
  - Runs on `push` (`main`, `dev`, `feature/**`, `chore/**`, `fix/**`) and `pull_request` (`main`, `dev`).
  - `backend-ci`: Python 3.11, installs `backend/requirements.txt`, compiles Python sources, runs `pytest backend/tests -k "not live_crawl" -v`.
  - `frontend-ci`: Node 22, runs `npm ci`, `npx tsc --noEmit`, and `npm run build` in `frontend/`.
- CD / automated deployment workflows are intentionally omitted until deployment targets are finalized.
- Keep `backend/requirements.txt` and `frontend/package-lock.json` in sync with `backend/Dockerfile` and `frontend/Dockerfile`.
