# General Engineering Rules

- Inspect affected code, tests, and conventions before editing.
- Keep solutions simple, pragmatic, and demo-ready — do not over-engineer (no microservices, Kubernetes, Redis, or Celery).
- Make the smallest complete change that satisfies requirements; avoid unrelated refactors.
- Follow ecosystem naming: Python modules/functions use `snake_case`; Python classes and TypeScript types/components use `PascalCase`; TypeScript values use `camelCase`.
- Use explicit type hints in Python and strict TypeScript types in the frontend.
- Handle expected failures explicitly with clear logs and Vietnamese user-facing messages.
- Verify changes with tests/builds before claiming completion, and report any skipped checks honestly.
- Update `.agents/memory/project.md`, `.agents/memory/architecture.md`, and `README.md` when repository structure or boundaries change.
