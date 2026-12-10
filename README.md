[# AI Business Knowledge Assistant

A bilingual workspace for asking questions about private documents and inspecting the cited passages behind each answer. The application combines a Next.js interface, a Laravel API and a private FastAPI retrieval service. Local mode runs with synthetic data and requires no paid provider account.

**Version 1.0 release candidate.** The application has passed the scoped local staging checks. Live verification of the current candidate, manual accessibility acceptance and production hosting qualification remain open. See the [release notes](RELEASE-NOTES.md) and [release review](RELEASE-REVIEW.md).

| Start here | Reference |
| --- | --- |
| Try a short portfolio walkthrough | [Synthetic demo](PORTFOLIO-DEMO.md) |
| Run locally | [Windows setup](#local-setup-windows-powershell) or [Docker Compose](#docker-compose) |
| Review architecture and data ownership | [Architecture](ARCHITECTURE.md) |
| Prepare a deployment and restoration drill | [Operations runbook](OPERATIONS-RUNBOOK.md) |

## What you can use

- Laravel Sanctum registration, login, seven-day API tokens, logout, and rate limits.
- Private PDF, DOCX, PPTX, XLSX, UTF-8 CSV/TXT, and Markdown uploads up to 10 MB. Content deduplication is scoped to the workspace, with background indexing, status, and retry.
- OpenAI embeddings and document Q&A with source excerpts and page references for PDFs.
- English and Arabic text support; saved question/answer history.
- User ownership enforced at the API and retrieval layers.
- Next.js workspace for sign-in, uploads, indexing status, document selection, saved conversations, citations, and model selection.
- Document deletion, reindexing, and follow-up questions with recent question context.

Local mode runs without API credentials and returns cited excerpts using keyword retrieval. Provider mode uses embeddings and an OpenAI-compatible chat endpoint for generated answers, summaries, and comparisons. SQLite stores the document index in both modes. The Docker setup uses PostgreSQL for application data. Scanned PDFs use OCR when configured. Legacy `.doc` files are unsupported.

```mermaid
flowchart LR
    UI[Next.js workspace] --> API[Laravel and Sanctum]
    API --> DB[(Application database)]
    API --> Library[(Private uploads)]
    API --> Queue[Indexing worker]
    Queue --> AI[FastAPI]
    API --> AI
    AI --> Parser[Isolated parser]
    AI --> Index[(Workspace scoped index)]
    AI --> Provider[Configured AI provider]
```

Laravel scopes retrieval to the authenticated user's authorized documents, then rechecks access before saving a generated answer. FastAPI retains the original source text and location. With a configured provider, the model supplies an exact supporting quote per claim. The API verifies the quote and citation identifier and adds the display citation itself.

Chat routes greetings and explicit two-number calculations locally without calling retrieval or a model. Company questions still use selected documents. Summary and comparison requests use a context that favors coverage across selected documents. Number badges in the library show the order used by references such as “the second document.”

Follow-ups use recent questions whose document selections remain authorized and selected for the new turn. Historical answers and excerpts are never sent back as evidence. Older messages without document provenance remain readable under the existing history policy and are skipped when building follow-up context. Search matches titles and message text within the active workspace. The history panel also shows recent topics and allows users to delete their accessible conversations.

To compare documents, select two to five ready files and choose **Compare selected documents**. Each file is compared with the first selected file. The report shows added, removed, and modified blocks of indexed text with source locations. It ignores whitespace-only changes and marks excerpts or blocks omitted by display limits. A numeric difference is shown only when one number changes in an otherwise identical passage. **Export JSON** runs the comparison again and checks access before downloading the current report. The comparison does not call a model or interpret legal or policy impact.

Use **Upload revision** on the current ready document to add a version. A revision has its own file, document ID, and index. The previous version remains current until the revision becomes ready. If indexing fails, retry or delete the failed revision before uploading another. Use **Show previous versions** to select an archived version for comparison. Archived versions are excluded from new chat retrieval. Organization restrictions and access grants apply across all versions.

Apply the database migrations before starting the updated Laravel API and queue worker. Keep archived versions if earlier conversations or comparisons need them. Deleting a current version does not restore an archived one.

## Local setup (Windows PowerShell)

Use PHP 8.5, Composer, Python 3.14, and Node.js 24.

```powershell
cd backend
composer install
cd ..
python -m venv ai-service/.venv
./ai-service/.venv/Scripts/python.exe -m pip install -r ai-service/requirements.lock.txt
python scripts/configure_local.py
cd backend
php artisan key:generate
php artisan migrate
cd ..
cd frontend
npm.cmd ci
cd ..
```

The setup script creates the shared Laravel–FastAPI service credential and defaults new installs to `AI_MODE=local`. Keep provider credentials in `ai-service/secrets.toml` locally. Copy `ai-service/secrets.example.toml` to start a new private file, and restrict its permissions to the account running FastAPI. On POSIX, set mode `0600`. On Windows, remove inherited permissions and grant the service account access.

```toml
[openai]
api_key = ""

[gemini]
api_key = ""
```

For production, inject `OPENAI_API_KEY` and `GEMINI_API_KEY` into the Python service environment. `GOOGLE_API_KEY` is an alias for Gemini. Non-empty process variables take precedence over the private TOML file, which takes precedence over the same credential variables in `ai-service/.env`. Within an environment source, `GEMINI_API_KEY` has priority over `GOOGLE_API_KEY`. Laravel's `backend/.env` contains the internal service URL and token.

Set `AI_MODE=provider` in `ai-service/.env` and restart FastAPI after editing settings or credentials. OpenAI is required for embeddings in provider mode. Gemini is optional unless `AI_GENERATION_PROVIDER=gemini` is selected. Set `OPENAI_MODEL` and `GEMINI_MODEL` to configure each provider's default model. Add comma-separated IDs in `OPENAI_MODELS` or `GEMINI_MODELS`. Personal workspaces can switch in the existing model picker. Organization workspaces keep OpenAI generation unless an owner opts into provider processing and pins a Gemini model. Gemini receives the selected context for generation, and OpenAI continues to embed uploads and queries.

Changing the generation model or provider needs no reindex when embeddings stay the same. Reindex after moving from local mode to provider mode or changing `EMBEDDING_MODEL` or the OpenAI embedding endpoint. `OPENAI_BASE_URL` accepts an operator-configured OpenAI-compatible HTTPS endpoint or loopback HTTP for development. Use endpoints that support embeddings and JSON chat responses. Gemini uses Google's fixed API endpoint. Provider timeouts and failures return safe errors without trying another provider automatically. [OpenAI embeddings](https://developers.openai.com/api/docs/guides/embeddings) · [Gemini generation API](https://ai.google.dev/api/generate-content)

Run these in four separate terminals from the project root:

```powershell
# Terminal 1: Python service
cd ai-service
./.venv/Scripts/python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001
```

```powershell
# Terminal 2: Laravel API
cd backend
php -d upload_max_filesize=10M -d post_max_size=12M artisan serve --host=127.0.0.1 --port=8000
```

```powershell
# Terminal 3: document indexing worker
cd backend
php artisan queue:work --tries=1 --timeout=330
```

```powershell
# Terminal 4: browser workspace
cd frontend
npm.cmd run dev
```

Open [the workspace](http://127.0.0.1:3000), create an account, and upload `samples/company-policy.txt`. Select it after indexing finishes and ask how much annual leave employees receive.

### First local account and organization owner

1. Open [the workspace](http://127.0.0.1:3000/) and click **New here? Create an account**.
2. Enter your name, email address, and a password with at least 12 characters. Confirm the password and click **Create account**. Registration signs you in.
3. Open **Organizations** in the sidebar. Enter **TechNova Solutions** in **Organization name**, then click **Create organization**. The account that creates the workspace is its owner.
4. To return, sign in with the same email and password. If needed, select **TechNova Solutions** in the **Workspace** menu. **Sign out** revokes the current browser session.

An organization name identifies the workspace. To make company details available as sources, put them in a document and upload it under that workspace. In hosted-provider mode, an organization owner must approve provider processing before indexing shared documents. Use the existing [synthetic sample](samples/company-policy.txt) for that first check.

Use **Overview** for recent activity, **AI Assistant** for questions, **Conversations** for history and export, **Documents** for upload and indexing, and **Organization** for membership and provider settings. Press **Ctrl+K** or **Cmd+K** to focus workspace search. From an open conversation, **Rename conversation** saves a private title in the current workspace. The [product review](PRODUCT-REVIEW.md) tracks the broader feature backlog.

### Organization workspaces

Open **Organizations** in the sidebar to create a workspace. The owner adds existing accounts using the account ID each user sees in their sidebar. Confirm the ID with the person through a trusted channel before granting access. The owner manages memberships. Managers upload, reindex, and delete organization documents. Members can read the library and ask questions. Each user's conversation history is private within that workspace. The workspace selector keeps the personal library separate from organization libraries.

API calls for a shared library or its conversations include `X-Organization-Id`. Laravel validates membership against the authenticated account. Requests without the header use the personal workspace. The workspace migration supports SQLite and PostgreSQL. Apply it with `php artisan migrate` and restart the Laravel queue worker and Python service before using organization workspaces.

Owners and managers can select **Restrict new uploads** or use **Manage access** on a shared document. They retain access and can grant named organization members access by account ID. Revoking a grant or deleting an organization document hides conversations that used it. Older organization threads did not record all selected documents. Once a workspace first uses document restrictions, those older threads are hidden from standard members.

### Upload screening and OCR

Document parsing runs in a bounded child process locally. Compose adds a parser container with networking disabled and exchanges bytes with it through a private Unix socket. The local child process is a development boundary. Use the isolated container for untrusted files.

Set `CLAMD_HOST` and optionally `CLAMD_PORT` to a private ClamAV daemon. Set `REQUIRE_MALWARE_SCAN=true` when scanning is mandatory. The service blocks indexing if the daemon is missing, times out, rejects the file, or returns an incomplete verdict. Keep the scanner on a trusted network and maintain current signatures.

Compose supplies Poppler and Tesseract for pages without a text layer. For a native installation, set `OCR_PDFTOPPM` and `OCR_TESSERACT` to absolute executable paths and install the language data selected by `OCR_LANGUAGES` (default `eng+ara`). OCR applies to up to eight pages within the parser time budget. OCR citations carry the original page number and an `OCR` label.

Open the frontend at `http://127.0.0.1:3000/`. FastAPI's root forwards to `http://127.0.0.1:8001/health`, which reports process liveness only. Use `http://127.0.0.1:8001/docs` for local Swagger or `http://127.0.0.1:8000/api/readiness` to verify Laravel's database and its authenticated FastAPI readiness request. FastAPI's own `/ready` requires the internal service token. Keep FastAPI bound to localhost for native development. Queue timeout signals are limited on Windows; use Linux workers for production.

## Try the API

```powershell
$demoPassword = [guid]::NewGuid().ToString('N')
$registration = @{name='Demo'; email="demo-$([guid]::NewGuid().ToString('N'))@example.com"; password=$demoPassword; password_confirmation=$demoPassword} | ConvertTo-Json
$session = Invoke-RestMethod http://127.0.0.1:8000/api/register -Method Post -ContentType 'application/json' -Body $registration
$headers = @{Authorization="Bearer $($session.token)"; Accept='application/json'}
# Use curl.exe for multipart upload (works in Windows PowerShell 5.1).
curl.exe http://127.0.0.1:8000/api/documents -H "Authorization: Bearer $($session.token)" -H 'Accept: application/json' -F 'file=@samples/company-policy.txt'
Invoke-RestMethod http://127.0.0.1:8000/api/documents -Headers $headers
# Replace 1 with the uploaded document ID; wait for status 'ready'.
$question = @{question='How many days of annual leave do employees receive?'; document_ids=@(1)} | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/api/chat -Headers $headers -Method Post -ContentType 'application/json' -Body $question
```

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/register`, `/api/login` | Obtain a bearer token |
| POST | `/api/logout` | Revoke the current token |
| GET | `/api/user` | Current user |
| GET, POST | `/api/organizations` | List memberships or create an organization |
| GET, POST | `/api/organizations/{id}/members` | List members or save a role using `user_id` and `role` (owner only) |
| DELETE | `/api/organizations/{id}/members/{member}` | Revoke a membership (owner only) |
| GET, POST | `/api/documents` | List or upload documents. Set multipart `supersedes_id` to upload a revision. |
| GET | `/api/documents/{id}` | Indexing status |
| GET | `/api/documents/{id}/versions` | Paginated authorized version history, newest first |
| GET, PUT | `/api/documents/{id}/access` | Read or replace a shared document's restriction and grants (owner or manager) |
| POST | `/api/documents/{id}/retry` | Retry or rebuild the index |
| DELETE | `/api/documents/{id}` | Remove the file and index. Saved excerpts remain in history. |
| GET | `/api/models` | Available answer models |
| POST | `/api/chat` | `question`, `document_ids` (may be empty), optional `conversation_id`; returns routing metadata |
| POST | `/api/document-comparisons` | Compare 2–5 authorized indexed documents in `document_ids`, with the first as baseline |
| GET | `/api/conversations?q=...` | Paginated conversations, optionally filtered by title or message text |
| GET, DELETE | `/api/conversations/{id}` | View messages and recent topics or delete the conversation |
| POST | `/api/search` | Search the current workspace with a JSON `query` of 2–120 characters |
| GET, POST | `/api/knowledge-bases` | List or create scoped collections |
| PUT | `/api/knowledge-bases/{id}` | Update collection name, department, and approval settings |
| PUT | `/api/documents/{id}/metadata` | Set folder, tags, and expiration |
| POST | `/api/documents/{id}/publish` | Publish an indexed draft |
| GET | `/api/documents/{id}/publication-history` | Review document metadata and approval events |
| GET | `/api/analytics?days=30` | Workspace usage for 7, 30, or 90 days |
| PUT | `/api/organizations/{id}/limits` | Set a workspace chat and report request cap |
| PUT | `/api/organizations/{id}/provider-policy` | Set provider consent and optionally pin a configured generation model |
| POST | `/api/organizations/{id}/invitations` | Create an account-bound invitation |
| POST | `/api/workspace-invitations/accept` | Redeem an invitation as its designated account |
| GET, POST | `/api/reports` | List or generate private report drafts |
| GET, PUT, DELETE | `/api/reports/{id}` | Open, edit, or delete a report draft |
| GET | `/api/reports/{id}/docx` | Recheck document access and download a report |
| PUT | `/api/conversations/{id}/messages/{message}/feedback` | Submit feedback on an owned assistant answer |
| GET | `/api/feedback/evaluation-candidates` | Export accepted evaluation candidates for curator review |
| GET | `/api/readiness` | Generic application and AI dependency readiness |

### Workspace tools

Use **Manage knowledge bases** to create department collections. A collection can require approval for new uploads and revisions. An indexed draft does not enter chat until an owner or manager publishes it. A revision does not archive its predecessor until publication. Expiration dates are inclusive in the application time zone, UTC by default.

**Search workspace** finds document names, folders and tags, knowledge-base names and departments, conversation titles and messages, and report titles. It returns at most ten visible items in each group and does not return excerpts. A report or thread can disappear from search if document access is revoked.

Organization owners can create a one-time invitation for an existing account ID. Share the code through a trusted channel. It expires in 24 hours, can be revoked, and can only be redeemed by its assigned account. This is account-bound onboarding. Email verification and SSO are separate needs.

Organization content is blocked from provider indexing and generation by default. An owner can enable provider processing from **Organizations** after reviewing the data handling terms. The consent applies to OpenAI embeddings and generation. Pin a Gemini model to approve sending generation context to Google for organization chat and reports. An explicit request for a different model is rejected while a pin is set. If the pinned model becomes unavailable, the owner can select a different model or clear the pin. Consent applies to new requests and cannot recall data already sent to a provider. Local mode remains available independently of consent and model pinning.

**Business reports** builds a cited draft from chosen documents. In local mode it assembles source excerpts. Provider mode requests a narrative using the existing claim and citation validation. Edits are labelled as user edits in DOCX exports. Export checks the original authorization scope again. Reports do not generate charts or infer financial totals.

**Give feedback** sends only the rating and text you choose to share with a reviewer. Approved examples can be downloaded as evaluation candidates. They do not enter the official corpus or become automatic regression tests.

Personal accounts and organization managers can view aggregate analytics. Organization owners can set a daily workspace chat and report request cap. A blank cap inherits `AI_DAILY_CHAT_LIMIT`; zero allows unlimited requests subject to API rate limits. The cap counts requests admitted to AI processing, including local calls and failed provider calls. `AI_GENERATION_RATES` is optional JSON keyed by model with integer `input` and `output` rates in micro-USD per million generation tokens. Unknown costs are missing values. These estimates exclude embedding and indexing charges and are not hard spending limits.

Conversation retention is disabled by default. Set `CONVERSATION_RETENTION_DAYS` to 1–3650 to configure inactivity-based retention. From `backend`, run `php artisan conversations:prune` to preview deletion. Run with `--apply` to delete matching threads and messages. A running Laravel scheduler applies the policy daily when retention is enabled. Review backup retention separately.

## Tests

```powershell
cd backend
php artisan test
cd ../ai-service
./.venv/Scripts/python.exe -m pytest -q
```

Tests mock the AI provider and do not incur API charges. They cover authentication, private uploads, cross-user isolation, indexing status, persistence, Arabic text, citation IDs, and upstream failures. Live model quality and real provider calls require a configured API key and separate evaluation.

With the workspace and its services running, use `python scripts/evaluate.py` to check expected answers, citations, abstention, and history via the frontend proxy. It creates a sample account and leaves its conversation history for inspection. It removes the sample file after the run. Pass `--input-price` and `--output-price` in USD per million tokens to estimate generation cost in provider mode. The estimate excludes embeddings and indexing.

On a dedicated synthetic test stack, run `python scripts/evaluate_organizations.py` to check organization uploads, retrieval, role restrictions, private history, and revocation. It creates a test organization and accounts.

Run the larger synthetic benchmark with the AI service virtual environment:

```powershell
./ai-service/.venv/Scripts/python.exe scripts/benchmark.py --split development --output artifacts --gate
./ai-service/.venv/Scripts/python.exe scripts/benchmark.py --split held-out --output artifacts --gate
```

The benchmark writes datasets, JSON reports, and HTML dashboards. It matches citations by document ID and exact passage. Use `--strict` to require every case to pass. Use `--variant baseline`, `lexical`, `screen`, or `combined` to reproduce the comparison of multilingual keyword matching and instruction screening. Use `--chunk-chars 200 --overlap-chars 30` with a separate output directory to compare smaller chunks. These variants measure local excerpt retrieval on short synthetic documents. See [the release review](RELEASE-REVIEW.md) for results and release blockers. Provider retrieval defaults to `RAG_RETRIEVAL=vector`. Set `RAG_RETRIEVAL=hybrid` to evaluate rank fusion. Reindex to apply changed chunk settings. Identical uploads are deduplicated for documents created after the hash migration. Existing rows remain readable and can be managed normally.

For a controlled provider-mode trial, set `RAG_CORRECTIVE_ENABLED=true` in the AI service and restart it. If the first context is empty after screening or lacks an explicit policy identifier such as `OPS-574`, the service tries lexical selection once over the same authorized passages. The retry reuses the selected document scope, configured context limits, and instruction screening. It uses no additional provider requests. Overflowing the budget or failing to find sufficient matching evidence results in abstention.

The retry defaults to at most 1,000 passages and a 100 ms cooperative deadline. Adjust with `RAG_CORRECTIVE_MAX_ROWS` and `RAG_CORRECTIVE_BUDGET_MS`. Set the flag to `false` and restart the service to roll back. Local excerpt mode keeps its normal retrieval path. Generate the synthetic comparison with `python scripts/benchmark_corrective.py --output artifacts/corrective` from the AI service virtual environment.

See the [live RAG assessment](LIVE-RAG-EVALUATION.md) for the paired OpenAI and Gemini results, the budgeted synthetic evaluator, and the targeted Gemini schema retest.

## Docker Compose

Create a root `.env` with `APP_KEY`, `AI_SERVICE_TOKEN`, and `POSTGRES_PASSWORD`. Generate an application key with `php artisan key:generate --show` from `backend` and use independently generated secrets for the other two values. Optionally add the provider settings listed above. Run `docker compose up --build` and open [the workspace](http://127.0.0.1:3000). Compose binds the frontend to loopback and persists PostgreSQL data, uploads, and the Python index in separate volumes. Keep those volumes together when backing up or restoring the stack.

The base Compose file is for local use. The production-compatible overlay uses private nginx and PHP-FPM. The runbook describes the HTTPS ingress, security settings, and target qualification. Public repository preparation requires a review of the exact staged tree and its reachable history. Environment files, runtime data, backup artifacts and raw verification logs belong outside the public source tree. [Operations runbook](OPERATIONS-RUNBOOK.md)

### Readiness and local restore drill

Use Laravel's `/up` for process liveness and `/api/readiness` for dependency readiness. A readiness failure returns a generic 503. Check Laravel connectivity, AI service configuration, and the parser and scanner dependencies. Laravel and FastAPI log the same `X-Request-Id` for API requests that cross the service boundary. Search the route template, status, latency, and request ID. Do not include prompts or private excerpts when sharing diagnostic logs. Readiness does not make a paid provider call.

On a disposable local stack, run `python scripts/load_local_readiness.py --url http://127.0.0.1:3000` for a bounded readiness baseline. The script measures the loopback proxy, Laravel, and FastAPI readiness path. Use the chat benchmark separately for retrieval latency.

### Recover interrupted indexing

From `backend`, run `php artisan documents:recover-indexing` to preview processing attempts older than 15 minutes. Add `--apply` to mark up to 200 attempts as failed. The existing **Retry indexing** action starts a new attempt for an authorized workspace editor. The upload is retained for retry and failed documents remain outside retrieval. A failed revision leaves the current published version available.

The Compose scheduler runs recovery every five minutes. For native development, run `php artisan schedule:work` alongside the queue worker to enable scheduled recovery. Keep the database queue reservation longer than the worker timeout. The defaults reserve a job for 360 seconds and give the indexing worker a 330-second timeout. Monitor pending jobs separately when a worker or queue is unavailable.

Laravel checks the attempt generation when a worker claims or publishes a document. FastAPI uses the same workspace-scoped generation when committing index data, so a previously started request cannot overwrite the index after a newer generation has reached FastAPI. Roll out the FastAPI update before starting Laravel workers with the additive indexing migration. Preserve generation state with the index during recovery.

For a consistent native SQLite backup, pause writes from the API and queue, stop indexing, and keep the two databases and private uploads together. The backup program checks SQLite integrity and writes SHA-256 checksums. Restore goes to a new directory only.

```powershell
python scripts/local_backup.py create backend/database/database.sqlite ai-service/data/knowledge.sqlite backend/storage/app/private artifacts/workspace-backup.zip --writes-paused
python scripts/local_backup.py verify artifacts/workspace-backup.zip
python scripts/local_backup.py restore artifacts/workspace-backup.zip artifacts/restore-drill
```

Restore the application database, knowledge index, and private uploads as one set. Point a separate stack at the restored copies and verify a known citation, document grants, and a reindex before returning it to service. Reconcile access revocations and deletions that happened after the snapshot before admitting users.

The archive contains private documents and excerpts in cleartext. Encrypt it at rest using your approved storage controls, restrict access, and keep secrets backed up separately. Checksums detect damage; they do not authenticate an archive. For PostgreSQL use a coordinated, encrypted database dump and matching index and upload snapshots taken with writes stopped. Rehearse the restore in staging. No verified production restore is recorded. Review and approve the migration and rollback plan before deployment. Never drop the version or publication schema while archived or reviewed data depends on it.
](https://github.com/mohammadbakerabbas840-hash)
