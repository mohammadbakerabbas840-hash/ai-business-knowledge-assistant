# Version 1.0 release candidate

Feature development is frozen. This candidate consolidates the tested local application and its operating procedures. The release decision is recorded in the [release review](RELEASE-REVIEW.md).

## User-facing features

- Search private workspace documents and ask questions with cited passages. Local mode uses extractive retrieval. Provider mode uses OpenAI embeddings and supports configured OpenAI and Gemini generation.
- Upload and version documents, review revisions, control document access, and share conversations with authorized workspace members.
- Work in English or Arabic with account-level language preferences, right-to-left layouts, and bilingual document support.
- Analyze CSV and Excel data using deterministic calculations. Inspect charts, source rows and methodology, then export CSV, XLSX or PDF.
- Collaborate through discussions, mentions, reviewer assignments and notifications.

## Runtime and recovery

- Next.js serves the browser workspace. Laravel handles identity, authorization, uploads, conversations and queue jobs. FastAPI handles retrieval and generation. A separate Linux parser runs without network access.
- The locally qualified runtime uses Caddy for HTTPS, nginx for private FastCGI dispatch, PHP-FPM, PostgreSQL and a persistent SQLite retrieval index.
- The clean Linux frontend build, synthetic HTTPS and Chrome workflows, disconnect and retry checks, and an isolated full-application restore passed in local staging. The restore audit reported seven checked index records and zero mismatches. The measured **23.896 seconds** applies to the small synthetic recovery drill.

## Release boundaries

The local candidate can be exercised with synthetic data and no API credentials. Browser automation covers selected accessibility workflows. Manual English and Arabic screen-reader and zoom observations remain pending. Live provider qualification of this candidate requires separate budget approval. Public hosting remains **NO-GO** until the intended environment is qualified and deployment is authorized.

The portfolio rehearsal exposed an unrelated handbook citation for a question about a missing role. The corrected local extractive selector requires the requested identity terms to appear together in a candidate passage. Six further English and Arabic absent-fact probes now abstain, and the cross-owner denial still passes. The original 100-case holdout and all 61 existing generalization cases retained their verified outcomes. [Release review](RELEASE-REVIEW.md#identity-evidence-correction)

Use the [portfolio demo](PORTFOLIO-DEMO.md), [architecture guide](ARCHITECTURE.md) and [operations runbook](OPERATIONS-RUNBOOK.md) for the handoff.
