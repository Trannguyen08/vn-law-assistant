# Git Workflow Rules

- Use Conventional Commits: `feat(<scope>): ...`, `fix(<scope>): ...`, `chore(<scope>): ...`, `docs(<scope>): ...`, `test(<scope>): ...`.
- Branch new work from `dev` (e.g., `feature/<name>`, `fix/<name>`, `chore/<name>`).
- Never force-push (`git push --force`) or rebase already-pushed branches.
- Never delete branches unless explicitly requested.
- Check `git status` before committing, pushing, or merging to ensure no `.env`, secrets, `data/`, `.venv/`, or `node_modules/` are staged.
- Keep commits focused on a single module or concern.
