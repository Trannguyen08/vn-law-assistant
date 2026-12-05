# Current Task

## Migrate Draft Code, Verify Tests, Clean Up `.agents/`, and Add CI (2026-11-30)

- **Branch:** `chore/ci-and-agent-setup` (branched from `dev`, not merged yet).
- **Completed:**
  - Migrated `doan_demo` into `vn-law-assistant` via 7 stacked feature branches (`setup-project`, `data-crawler`, `data-processing`, `api`, `admin`, `chatbox`, `testing`) and merged into `dev` and `main`.
  - Copied runtime `data/` from `doan_demo/data` to `data/` (gitignored).
  - Set up standalone `backend/.venv` (Python 3.11) and `frontend/node_modules`, verified backend `pytest` and frontend `tsc` + `vite build`.
  - Replaced legacy InvestIQ `.agents/` memory and rules with concise, `vn-law-assistant`-specific guidance.
  - Added GitHub Actions CI workflow (`.github/workflows/ci.yml`).
- **Next:**
  - Review and merge `chore/ci-and-agent-setup` when ready.
  - Add CD workflow when deployment target is finalized.
