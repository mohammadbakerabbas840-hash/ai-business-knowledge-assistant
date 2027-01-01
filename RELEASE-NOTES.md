# Version 1.0 release candidate

## Phase G review build | 27 December 2026

This is an untagged, local candidate. The reviewed Phase F checkpoint is `dc99efb`. The review patch pins Carbon 3.17.0 for two CPU-exhaustion advisories and keeps the immutable scanner configuration LF on Windows checkouts. There is no schema or provider change. Rebuild PHP-FPM, migration, queue and scheduler images together and requalify the scanner route. A clean checkout must supply the same configuration bytes. Treat all earlier release claims as historical.

New and legacy originals require valid screening. An unavailable or stale scanner can prevent uploads and readiness. Legacy data may require authorized re-screening. Local extractive answers and OCR require human source verification. See [current evidence and open gates](PHASE-G-ACCEPTANCE.md), including the unresolved Python audit. No release or deployment approval is implied.

Feature development is frozen. This candidate consolidates the tested local application and its operating procedures. The release decision is recorded in the [release review](RELEASE-REVIEW.md).

## Known limitation from final CV acceptance

The owner confirmed all six programming languages with one relevant citation. Project descriptions and technologies were recovered. A completed-projects answer still included ongoing work and a separate AI-assisted development section. Check the cited status and section heading before describing work as complete.

## User-facing features

- Search private workspace documents and ask questions with cited passages. Local mode uses extractive retrieval. Provider mode uses OpenAI embeddings and supports configured OpenAI and Gemini generation.
- Choose Default, OpenAI, or Google Gemini in the Home or AI Assistant composer when the workspace allows it. A selection is remembered in the current browser for that account and workspace. You can switch models between messages or regenerate a question with the current selection. Replies show the model used, and usage analytics separate reported generation tokens and estimated costs by provider.
- If the model catalog fails to load, the composer keeps Default accessible and offers a retry. A saved model that is missing from the available choices still requires an explicit selection before sending.
- Upload and version documents, review revisions, control document access, and share conversations with authorized workspace members.
- Work in English or Arabic with account-level language preferences, right-to-left layouts, and bilingual document support.
- Analyze CSV and Excel data using deterministic calculations. Inspect charts, source rows and methodology, then export CSV, XLSX or PDF.
- Collaborate through discussions, mentions, reviewer assignments and notifications.

## Workspace interaction update

- Open quick navigation with Ctrl+K or Cmd+K. Filter workspace actions and recent conversations locally, then use the arrow keys and Enter to open a result. Use the compact sidebar on larger screens or collapse individual groups.
- See file types, upload progress, and indexing status beside chat attachments. Jump to the latest message on demand, expand longer replies, and move between citations through the permission-checked preview.
- Inspect additive spreadsheet pivots as stacked bars, toggle series, open a larger chart with an exact-value table, and filter or page through result rows. Downloads still use the full authorized calculation.
- Preview edited report text, navigate its Markdown headings and evidence references, expand individual comparison changes, or browse documents as a grid with a folder filter.
- The workspace uses shared CSS motion and honors the operating system's reduced-motion preference. The spreadsheet workspace loads on demand.

The production build comparison measured 229,726 versus 232,578 gzip bytes for CSS and JavaScript linked by the initial signed-out page. All emitted JS and CSS chunks measured 229,726 versus 238,266 gzip bytes. These measurements compare local builds and cover transfer size.

The historical frontend measurements above describe an earlier UI change. Release the current candidate only as a coordinated, qualified service set. Use the [rollback procedure](OPERATIONS-RUNBOOK.md) to preserve screening, identity and index compatibility.

## Runtime and recovery

- Next.js serves the browser workspace. Laravel handles identity, authorization, uploads, conversations and queue jobs. FastAPI handles retrieval and generation. A separate Linux parser runs without network access.
- The locally qualified runtime uses Caddy for HTTPS, nginx for private FastCGI dispatch, PHP-FPM, PostgreSQL and a persistent SQLite retrieval index.
- The clean Linux frontend build, synthetic HTTPS and Chrome workflows, disconnect and retry checks, and an isolated full-application restore passed in local staging. The restore audit reported seven checked index records and zero mismatches. The measured **23.896 seconds** applies to the small synthetic recovery drill.

## Release boundaries

The local candidate can be exercised with synthetic data and no API credentials. Browser automation covers selected accessibility workflows. The owner confirmed all six English and Arabic Narrator, navigation and zoom cases. The 28 December candidate improves contrast, notification wrapping, review focus and live feedback. [Workflow-specific Narrator observations](ACCESSIBILITY-CHECKLIST.md#remaining-evidence-for-the-accessibility-gate) remain open. Live provider qualification of this candidate requires separate budget approval. Public hosting remains **NO-GO** until the intended environment is qualified and deployment is authorized.

The portfolio rehearsal exposed an unrelated handbook citation for a question about a missing role. The corrected local extractive selector requires the requested identity terms to appear together in a candidate passage. Six further English and Arabic absent-fact probes now abstain, and the cross-owner denial still passes. The original 100-case holdout and all 61 existing generalization cases retained their verified outcomes. [Release review](RELEASE-REVIEW.md#identity-evidence-correction)

Use the [portfolio demo](PORTFOLIO-DEMO.md), [architecture guide](ARCHITECTURE.md) and [operations runbook](OPERATIONS-RUNBOOK.md) for the handoff.
