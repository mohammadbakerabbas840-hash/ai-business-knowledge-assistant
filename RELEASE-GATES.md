# Stability and release qualification

Use [REGRESSION-REGISTRY.md](REGRESSION-REGISTRY.md) for incident history and the matching tests. The [functional audit](FUNCTIONAL-AUDIT.md) records prior feature evidence and limitations. Public production requires a separate approval after successful qualification.

## Automated qualification

The GitHub Actions job **release-gate** requires successful synthetic regression, PostgreSQL regression and Compose/browser jobs. Require that check in branch protection or the release approval process. A skipped or failed dependency fails the aggregate check. Preview builds may be inspected while the check is pending. Promotion requires the successful check for the candidate revision. The workflow contains no deploy job.

| Gate | Enforced evidence |
|---|---|
| Laravel and Python | Laravel SQLite, FastAPI, configuration contract, backup and evaluation regression suites. Dependency audits are part of the same job. |
| PostgreSQL | Laravel runs against a disposable PostgreSQL instance with the race barrier flag and fails on skipped tests. Separate disposable pgvector databases cover two lifecycle tests and the empty-target import. CI checks the XML for the expected test count and rejects skips. |
| Retrieval and frontend | Both original RAG splits and eight frozen generalization datasets must pass. The generalization gate runs with experimental expansion disabled and rejects unsupported answers and unattributed excerpts. Next.js must build and the translation audit and release-route tests must pass. |
| Docker startup and recovery | Compose must reach readiness, serve synthetic personal and organization workflows and report the candidate revision from all three services. The persistence drill recreates the application containers in the synthetic project and verifies original SHA-256 and an authorized citation. |
| Browser acceptance | Chrome runs authentication and expiry, English/Arabic layouts, provider catalog and selection, Stop/retry, stream faults, sharing/reviews, authorized original downloads, and charts and export interactions. |
| General provider conversation | Offline FastAPI provider fixtures cover OpenAI default, Gemini, reference-free output, bounded history and failure codes. Laravel tests cover same-conversation history and current permissions. |

The Docker/browser job uses the Chrome shipped on GitHub's Ubuntu 24.04 image. [Runner image inventory](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md)

## Configuration and release identity

| Profile | Contract and intentional limits |
|---|---|
| Local | SQLite and private filesystem are the defaults. Run `scripts/configure_local.py` for the loopback service URLs and shared token. Provide an explicit frontend `LARAVEL_URL` for preflight. `AI_MODE=local` intentionally offers excerpts and deterministic routing. |
| Compose and CI | Browser calls the local frontend. Next.js calls `http://api:8000` and Laravel calls `http://ai:8001`. Database, uploads and index are persistent Docker volumes by default. The CI fixture uses local AI and disposable auth, DB and data. An explicit `AI_INDEX_DSN` is now passed to FastAPI. Compose's base profile still uses a local upload disk. |
| Hosted staging | Maintain distinct database, private uploads, credentials and queue. Keep `APP_DEBUG=false`. `AI_SERVICE_URL`, `LARAVEL_URL` and explicit `AWS_ENDPOINT` must be origins. Hosted S3 endpoints use HTTPS and a configured hosted index DSN requires `sslmode=verify-full`. Use authorized model identifiers and the exact inventory signature for the index readiness check. |
| Production | Use only the approved and qualified release configuration. Validate TLS, private service routing, backup/restore, monitoring and provider quota on target. Use a shared Laravel cache across HTTP workers to preserve the duplicate-turn lock. |

Run `python scripts/check_configuration.py --ai-env <file> --laravel-env <file> --frontend-env <file> --indexed-with <inventory-signature>`. Add `--hosted` for the hosted contract and `--ai-secrets <path>` if this profile reads a private TOML file. Omit a service's env-file argument to check process environment values for it. The command prints configuration field names and fixed errors. It does not contact providers or inventory a live index. Use a trusted backup or approved read-only inventory for the signature. Workspace model pinning and provider credentials are validated by the application. Local excerpts, default OpenAI access for an opted-in unpinned organization, and an explicit Gemini pin for an organization are intentional rules.

Use a Git SHA in `RELEASE_REVISION` for each image or managed service. If unset, Laravel and FastAPI recognize Render's `RENDER_GIT_COMMIT`, and Next.js recognizes `VERCEL_GIT_COMMIT_SHA` at build time. Next.js embeds the sanitized build revision in the artifact. An unrecognized value becomes `unidentified` and fails exact revision qualification. The protocol version describes wire compatibility and permits rolling releases within one protocol. A patch version can change without a protocol change.

Through the frontend run `python scripts/check_release.py --url https://<staging-origin> --revision <git-sha>`. The endpoint returns only three sanitized revisions, a small protocol identifier for each service, and a compatibility status. FastAPI's metadata endpoint requires the internal token. Explicit caller protocol mismatches fail before AI processing. Legacy callers can still operate during rollout, but a legacy service without release metadata fails the qualification probe. Laravel readiness rejects mismatched AI protocol headers and readiness responses that lack the expected JSON status.

## Rollout, rollback and runtime

1. Build all services from the same reviewed revision. Snapshot staging database, uploads and index. Pause ingestion or migrations that change index schema or embedding identity. Record current working revisions and schema before cutover. [Persistent storage runbook](PERSISTENT-STORAGE.md)
2. Deploy FastAPI and the parser first, then Laravel and its workers, then the frontend. Use a temporary independent hostname or stack if an incompatible protocol or embedding change is needed. Keep traffic on a compatible stack.
3. Run the configuration and exact-revision probes, then the synthetic authorization, download, model routing, cancellation and database recovery checks. When changing embedding mode, model or endpoint identity, preserve the old index and explicitly reindex staged originals. A generation-only model change can reuse the embedding index.
4. If qualification fails, route back to the previous coherent set of revisions. Roll the application back in reverse order if needed. Preserve private data and avoid reverting a storage schema or index into an incompatible backend. Restore an approved coordinated snapshot only when application rollback cannot recover service.

FastAPI readiness now borrows a PostgreSQL connection for up to one second and applies one-second SQL statement and lock limits only inside its readiness transaction. Ordinary query settings retain their existing limits. Laravel gives the protected AI readiness probe four seconds and rejects a successful HTTP response that is a login page or unrelated JSON. Failed probes return 503. Release metadata distinguishes protocol incompatibility from an unavailable peer. Longer index calls, provider timing, cache invalidation and managed-proxy disconnects still need qualification on the real target. Use the existing request ID and private service logs to investigate failures. [Operations runbook](OPERATIONS-RUNBOOK.md)

## Acceptance baseline

This matrix defines the acceptance criteria and gate for each feature. **Local pass** covers the automated and synthetic integration scope in its row. See the [combined working-tree run](RELEASE-REVIEW.md#combined-working-tree-test-report) for executed checks and their results.

| Feature | Expected behavior | Automated and integration evidence | Status and limitation |
|---|---|---|---|
| Authentication and account preferences | Register, sign in/out, expire and revoke a token with account-scoped language settings | Laravel auth, account, cache and locale checks. Chrome auth and RTL suite | Local pass. Hosted CSP and auth headers pending |
| Organizations and workspace grants | Isolate personal and team documents. Apply membership, role and revocation before use | Laravel authorization and PostgreSQL race tests. Organization smoke | Local pass. Hosted concurrent load pending |
| Upload, OCR, parser and malware controls | Accept allowed files privately and publish only validated indexed generations | Laravel and FastAPI upload, worker, parser, OCR and scanner protocol tests. Compose parser smoke | Local pass. Actual hosted scanner and OCR sample set pending |
| Revisions, retry, deletion and storage persistence | Preserve originals and authorized indexes across restart. Fence stale attempts and report failed indexing | Laravel integrity, storage and job fixtures. PostgreSQL fencing, index import and Compose persistence drill | Local pass. Actual R2, Neon and cross-store restore pending |
| Document preview, original downloads and citation links | Preview and download only currently authorized sources, preserve bytes and names | Laravel SHA-256, revoked grants and in-flight tests. Browser downloads and citations | Local pass. Actual hosted bucket transfer pending |
| Knowledge bases, search and comparison | Respect scope and publication rules while finding and comparing authorized content | Laravel authorization and data tests. Organization and application smoke plus browser search | Local pass. Hosted performance pending |
| Model selection and routing | Show configured models, enforce workspace policy and fail explicitly when unavailable | FastAPI config and mocked provider tests. Laravel model/usage tests. Chrome catalog and selection | Local pass. Real provider permissions, limits and model availability pending |
| General conversation and document-grounded chat | Answer general prompts without RAG, preserve permitted context and require evidence for grounded claims | FastAPI general and evidence tests, Laravel scoped history tests, benchmark and browser chat | Local pass. Independent human review of live answers pending |
| Streaming, Stop, retry and replay | Send heartbeats, handle partial frames, cancel safely and avoid duplicate saved replies | FastAPI cancellation and timeout tests, Laravel replay tests, Chrome stream-fault and composer checks | Local pass. Managed-proxy disconnect, provider usage and billing pending |
| Conversation management and collaboration | Create, rename, search, share and revoke conversations. Scope discussions and mentions. Regenerate the latest answer in its original authorized scope | Laravel scoped regeneration, retry and revocation tests, native PostgreSQL barriers and Chrome regeneration and collaboration | Local pass. Legacy turns with unverified source scope cannot be regenerated |
| Reviews, notification inbox and feedback | Validate reviewer and recipient visibility and handle revocation | Laravel role and inbox tests, PostgreSQL overlap tests and Chrome reviews | Local pass. Hosted alert delivery pending |
| Business reports and spreadsheets | Keep report evidence and authorized spreadsheet results. Preserve charts and export output | Laravel export tests, FastAPI calculations and PDF tests, browser spreadsheet and export workflows | Local pass. Large-hosted-workload capacity pending |
| Usage analytics and limits | Display provider totals and measured cost where known. Enforce request limits | Laravel model-switching, analytics and quotas tests | Local pass. Provider invoice reconciliation and interrupted usage pending |
| English, Arabic, RTL and accessibility | Preserve locale and support mobile and keyboard interactions | Translation audit, browser auth, model, original downloads, preview and spreadsheet checks | Local automation passed. Owner confirmed 6/6 bilingual Narrator and zoom cases. [Workflow speech and correction review](ACCESSIBILITY-CHECKLIST.md#remaining-evidence-for-the-accessibility-gate) still required |
| Release topology, deployment and recovery | Match approved service revisions and block incompatible promotion | Release-route contracts, exact revision check, readiness and Docker recreation gates | Hosted qualification, monitoring, restore and approval pending |
