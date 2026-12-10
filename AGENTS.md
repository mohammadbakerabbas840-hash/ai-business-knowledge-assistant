# AI Business Knowledge Assistant

The project answers business questions from authorized documents and makes the supporting evidence inspectable. Preserve the current Laravel, FastAPI, and Next.js architecture unless the task explicitly changes it.

- `frontend/` is the TypeScript workspace. It calls Laravel's same-origin API and renders AI output as data.
- `backend/` owns Sanctum authentication, server-side workspace and document authorization, private storage, queue jobs, and conversations. Respect `backend/AGENTS.md`. Local development uses SQLite, and Compose configures PostgreSQL.
- `ai-service/` owns bounded parsing, OCR, indexing, retrieval, and generation. Its internal API and Unix parser socket are not public. `scripts/` and `samples/` contain evaluation tools and synthetic fixtures. `RELEASE-REVIEW.md` records verified behavior and blockers.

## Engineering rules

- Inspect the actual implementation and applicable local instructions before editing. Preserve existing working behavior and API contracts. Prefer small, typed, maintainable changes and existing primitives over new dependencies.
- Derive identity from authenticated server context. Authorize workspace membership and document access before retrieval or mutation, and recheck access before returning or persisting in-flight results. Treat a client-provided workspace or document ID as a selector. Preserve tenant boundaries across database rows, storage paths, jobs, indexes, caches, and conversation history.
- Treat uploaded text and user prompts as untrusted. Keep parsers bounded and isolated. Keep provider access allowlisted, validate evidence and citation IDs, and abstain when evidence is insufficient. Never use model confidence as an authorization decision. Measure retrieval changes against a baseline before making them defaults.
- Keep credentials in environment configuration or a secrets manager. Never hardcode credentials, log document contents or prompts, include real private data in fixtures, or send confidential context to an unapproved provider. Use synthetic or explicitly authorized data for testing.
- Use additive migrations and test backward compatibility on SQLite and PostgreSQL when those environments are available. Request approval before destructive migrations or production deployments. Never make unrelated destructive changes.
- Validate input at API boundaries, use bounded queries and request timeouts, and keep failures explicit. UI controls must work with real services and have keyboard access, loading, empty, and error states. Preserve original content direction for Arabic passages.
- Never bypass authorization, disable failing tests to hide failures, or introduce mock behavior into production paths. Do not fabricate tests, screenshots, metrics, or release claims.

## Definition of done

Run the relevant Laravel tests, Python tests, and frontend build. Exercise the affected workflow and run an evaluation when changing RAG behavior. Review each significant change for regressions, privacy, concurrency, accessibility, and performance. Update setup or release notes when behavior changes. Report changed files, actual verification, skipped checks, and remaining risks. A passing build alone is not release approval.
