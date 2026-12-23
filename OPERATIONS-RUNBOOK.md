# Hosting and recovery runbook

The current release decision is **NO-GO for public hosting**. Use this procedure on an approved isolated Linux staging environment with synthetic data. The existing Compose file is a staging smoke configuration. Its Laravel HTTP process uses the development server.

## Document quarantine and legacy re-screening

Set `DOCUMENT_SCREENING_MODE=required` in Laravel and FastAPI. Configure the FastAPI private scanner with `CLAMD_HOST` and `CLAMD_PORT`. Set matching `DOCUMENT_RECEIPT_MAX_AGE_SECONDS` (default 604800) and `DOCUMENT_SIGNATURE_MAX_AGE_SECONDS` (default 86400) on both services. A clean result requires stable, fresh scanner signature metadata before and after `INSTREAM`. Index and Laravel eligibility expire with the receipt. Keep clocks synchronized. Readiness requires both a successful PING and a valid VERSION response with a positive serial and a current signature timestamp. Interpret the daemon date in UTC; configure the scanner accordingly. Future, stale or missing metadata cannot issue a clean receipt. A positive detection still takes precedence over unavailable metadata. An outage does not invalidate an existing, unexpired clean receipt by itself. Qualify the expected ClamAV version response, signature timezone and updates with a clean scan and a controlled rejection before opening document routes.

Use a maintenance window. Suspend public traffic, stop the scheduler and Laravel workers, allow or terminate active operations safely, and confirm both relational and index leases are settled. Take a coordinated backup of the database, index and private originals. Apply the additive migration with `php artisan migrate --force --no-interaction`. It leaves original bytes and indexes in place and marks old documents `unverified` without backfilling source identities. Deploy a matching FastAPI, Laravel web and worker, and Next.js revision. The protected FastAPI version and readiness checks and individual Laravel-to-FastAPI requests enforce protocol 2 and the effective screening policy. Required-mode Laravel calls a versioned `/quarantine/v2` path that an older FastAPI image cannot handle, including if it replaces a compatible instance after preflight. Keep routes closed if compatibility or readiness fails. The FastAPI index now needs an additive upgrade before startup. With writers stopped, use the protected index schema owner to run `psql -v ON_ERROR_STOP=1 -f ai-service/index_schema.sql`, then apply the [runtime grants](PERSISTENT-STORAGE.md). Check effective grants, including inherited privileges: the runtime needs SELECT and INSERT, not UPDATE or DELETE, on `knowledge_index.screening_revocations`. The existing tables retain their normal privileges. SQLite upgrades on the first writable open. Both upgrades preserve earlier inline revocations. Verify the revocation inventory and resolve malformed legacy markers before proceeding. Existing clean receipts from earlier policies are ineligible under `clamav-instream-v3`. Re-screen the approved originals. No changes to the scanner network boundary are included.

An upload or approved retry starts `pending`. A complete clean scan and successful indexing publish `clean` for that exact version and generation. A detected original becomes `infected`, stays quarantined, and cannot be retried through the ordinary route. Unavailable or incomplete screening becomes `scanner_failed` and can be retried once scanner health is restored. A clean scan followed by a parsing or indexing failure does not make the document usable. Deletion remains available for authorized managers or owners, including while quarantined.

To re-screen a legacy library, keep provider mode off and use the authorized **Reindex** or **Retry indexing** action on each approved document. Start with a small batch and wait for the background worker to finish. Verify the library indicates eligibility, the original downloads with the expected digest, and an authorized query returns the expected citation. Use identical-original recovery only when the stored original is missing and its existing SHA-256 is known. Do not re-create infected documents as a workaround. SQLite index import deliberately clears index-side scan provenance. After a restore, keep routes closed until trusted relational scan records, exact original bytes, and current index identities agree. Re-screen missing, mismatched, legacy, or untrusted records.

Strict mode also withholds legacy conversations without reliable source tracking. New Personal and organization conversations retain source dependencies. Saved reports and conversation snapshots require the exact original digest and version for every tracked source. Re-screening the same bytes and version can restore eligibility with a new generation. A replacement or missing historical provenance keeps the artifact withheld.

The synthetic-only profile is permitted only with `APP_ENV=local` or `testing`, `AI_MODE=local`, and `DOCUMENT_SCREENING_MODE=synthetic-local` on both services, without a required scanner or Render runtime markers. Use it only for disposable fixtures. Originals and indexes produced without scanning remain `unverified`. Use `APP_ENV=production` and required screening for hosted operation.

A positive ingestion or spreadsheet scan revokes the original across indexing generations and marks the matching Laravel original infected. The ledger is independent of indexed chunks; include it in backups even when no searchable documents exist. Never truncate it to resolve a failed retry. An idempotent delivery requires HTTP 204 from the internal revoke endpoint. If index revocation fails after the detection, Laravel persists pending reconciliation and quarantines the original immediately. Run `php artisan documents:recover-screening-revocations` if the scheduler is stopped. The scheduled job otherwise retries every five minutes. Investigate any pending revocations before opening traffic after a restore. Keep affected index routes closed until reconciliation succeeds if either store was independently restored. Compare all relational infected identities with the restored ledger, not just pending acknowledgements. A rollback of only the index can lose previously acknowledged denials. If an index write and delivery to Laravel both failed or a backup cannot be reconciled, keep access closed and investigate the unmatched originals. A new clean response is not proof that an earlier detection can be disregarded.

For rollback, close document and derived-content traffic and stop workers and the scheduler before switching versions. Roll back the service set together to a verified quarantine-aware revision and keep additive columns in place where compatible. If the only available rollback predates quarantine, keep the isolated environment in maintenance. Before reopening, restore a matched backup and redeploy a compatible quarantine-aware release, verify pending revocations, then re-screen approved content. An older application can ignore screening even if the additive columns remain in place. A migration rollback removes receipts and source provenance. Never treat it as a way to restore document eligibility.

## Build and qualify the release

Use the [release gates and acceptance matrix](RELEASE-GATES.md) when promoting a candidate. Run configuration preflight against protected staging configuration and pass the expected embedding signature from a trusted index inventory. Supply the same approved Git revision to Next.js, Laravel and FastAPI. Verify that revision through the frontend with `python scripts/check_release.py --url <frontend-origin> --revision <git-sha>` and require the aggregate GitHub check. During a failed rollout, return traffic to the previous compatible service set before changing the database or index. Consult the [regression registry](REGRESSION-REGISTRY.md) for the associated tests.

For the frontend, use the checked-in lockfile and the Docker BuildKit npm cache. The Dockerfile validates Linux SWC and Sharp before copying source and building Next.js. Its build context excludes Windows dependencies and local Next.js outputs. If registry downloads stall, use an isolated builder and hydrate the cache from the official tarballs. Validate each archive against the lockfile SHA-512. On a forced no-cache rebuild, mount verified cache inputs and seed the npm cache in the same dependency-install step. Set `NPM_OFFLINE=true` and use `--network none` for the offline build. Keep the npm cache and seed files outside the published image. Record the resulting image ID and compare application source checksums with the release tree before switching any service to that image. [Build evidence](artifacts/knowledge-verify-b8b24b2e1b/frontend-clean-rebuild-final.log)

The 10 December build can be replayed from the repository root with its saved verification inputs.

```powershell
$frontendProof = 'artifacts/knowledge-verify-b8b24b2e1b'
docker build --pull=false --no-cache --network none --build-arg NPM_OFFLINE=true --build-context "verifiedseed=$frontendProof/frontend-verified-tarballs" --build-context "previouscache=$frontendProof/frontend-linux-ci" --progress plain -f "$frontendProof/Dockerfile.frontend-offline" -t knowledge-frontend:qualification frontend
```

The opt-in `compose.fpm.yaml` overlay uses a private nginx FastCGI gateway and PHP-FPM. Caddy remains the HTTPS ingress. Use the overlay with `compose.yaml` in a fresh local project and a loopback port override when other staging projects are active. Keep the original staging containers and volumes available for rollback. The FPM pool uses four request workers with a 175-second hard request limit and a 180-second graceful shutdown window. The internal gateway has a 178-second FastCGI read timeout. Those limits leave room for the existing 165-second Laravel-to-AI request deadline and the 180-second Next.js proxy timeout. Confirm the limits and drain behavior with an in-flight stream before promoting the overlay. [PHP-FPM configuration](https://www.php.net/manual/en/install.fpm.configuration.php) · [nginx FastCGI settings](https://nginx.org/en/docs/http/ngx_http_fastcgi_module.html)

The browser API uses `Authorization: Bearer` and credential responses must carry `Cache-Control: private, no-store`. Laravel expires each token after seven days and deletes the current token on logout. The browser stores that token in `sessionStorage`, so trusted JavaScript can read it and an XSS flaw would threaten it. The browser does not attach this credential automatically to cross-site requests. Cookie-authenticated CSRF checks apply only if a future deployment explicitly introduces cookie-backed API authentication. Retain same-origin routing, disable CORS for this topology, require HTTPS at ingress and verify anonymous writes fail.

The Next.js workspace response uses a fresh CSP nonce and `private, no-store`. Keep this header consistent with the rendered document and preserve inline chart styles. The API middleware adds `private, no-store` to protected responses. For Docker registry diagnosis, probe the public authentication URL with normal certificate verification and record only status and timings. A successful host probe does not establish Docker Desktop's transfer performance. Retain cached layers, bound retries, and confirm image acquisition before running Compose qualification.

Before another FPM pull, inspect the Linux/amd64 manifest and the missing layer. The 9 December retry had cached the surrounding layers and still needed the 117,839,014-byte FPM blob. The bounded alternative uses the Docker Official Images public mirror only when its platform digest exactly matches the Docker Hub digest. Keep TLS verification enabled and keep the running staging projects available. [Layer evidence](artifacts/knowledge-verify-b8b24b2e1b/fpm-registry-layer-probe.log) · [Official mirror](https://gallery.ecr.aws/docker/library/php)

### Bounded live interruption verification

1. Obtain fresh authorization for one run with a **US$0.05 ceiling**. Use an isolated synthetic stage and separate provider projects or keys with a recorded usage baseline. Verify the exact model IDs and current rates before enabling live calls. OpenAI now labels GPT-4.1 mini deprecated. If the approved model is unavailable, stop that case and recalculate the plan before selecting another.
2. Instrument the test-only provider transport to reserve costs and count each actual send before it occurs, including connection retries. Cap the entire run at 12 embedding attempts and four generation attempts for each provider. Require one short synthetic passage per policy. Bound embedding input to 5,000 UTF-8 bytes per attempt and generation request input to 7,000 bytes per attempt. Reserve one token per byte and up to 1,200 billed output tokens per generation, including Gemini thinking tokens. Confirm those model-specific bounds preflight. Disable grounding tools and stop before any send that exceeds the attempt or cost budget. At the checked standard rates the upper reservation is **US$0.03428**. [OpenAI generation rates](https://developers.openai.com/api/docs/models/gpt-4.1-mini) · [OpenAI embedding rates](https://developers.openai.com/api/docs/models/text-embedding-3-small) · [Gemini generation rates](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite)
3. Through the HTTPS proxy, disconnect once during embedding, before the first checked claim and after a checked claim for each provider. Retry the last interrupted turn with the same UUID. Replay the successful response and check for one saved message pair and zero extra upstream requests. Record browser cancellation, Laravel cleanup, provider socket closure, provider acknowledgement and usage as separate observations. Missing usage retains the full reservation until provider billing evidence is available.
4. The existing `scripts/evaluate_live_rag.py --cancellation-only` harness runs with a disposable Laravel database and FastAPI index. For target qualification, use the same pre-send guard and scenarios through the intended Caddy, Next.js, nginx and PHP-FPM chain. Qualify timeout and malformed-stream recovery with the offline fixture. Save redacted timings, request IDs and attempt counts in the release evidence.

### Production deployment and qualification checklist

- Record the intended host, deployment window, versioned images, expected workload, and rollback images. Validate the Compose inputs with `config --quiet`, inject protected settings, and rehearse migrations and service startup in an isolated target-compatible environment.
- Publish only the HTTPS ingress. Verify the real certificate chain and renewal, redirects, CSP and application headers, production DNS, private service bindings and internal authentication. Verify same-origin sign-in, session expiry, authorization, upload, parsing, search and cited streaming using synthetic accounts.
- Exercise heartbeat delivery and disconnect before and after a claim over the actual target proxy. Verify timeout recovery, queue recovery and health checks. Record latency and capacity under representative traffic. Reconcile provider requests only after the approved live run.
- Confirm alert delivery to the intended destination. Restore matching database, document and index snapshots on an isolated instance. Record recovery time and recovery point. Rehearse rollback and check that old and new versions remain compatible with any additive migrations.
- Obtain the owner’s screen-reader and zoom observations. Record each result in the release review and retain the public hosting decision until target evidence and deploy authorization are recorded.

### Candidate publication checklist

- Create the candidate commit in the intended repository, then record its commit ID and image digests. Use the [release review](RELEASE-REVIEW.md) to associate historical test runs with their exact stages and the candidate source comparison.
- Review the staged file list and reachable history, including tags and branches intended for publication. Scan both for provider keys, bearer tokens, signing keys, database exports, stored documents, diagnostic logs and private evidence. Review screenshots and binary samples separately. If a credential appears in history, revoke or rotate it and prepare clean publication history before pushing.
- Confirm environment templates contain empty provider credentials. Keep live environment files, secrets, raw evidence and restore archives outside the public repository. Git ignore rules protect normal inclusion of untracked files. The final publication check also covers files already tracked or explicitly force-added.
- Decide the distribution license and repository visibility before publication. Attach the release notes and record the approved publication scope.

In the intended Git checkout, run these read-only checks first. The cached name list is the scope for scanning staged blobs, and the commit list identifies the refs for the history audit.

```powershell
git rev-parse --show-toplevel
git check-ignore -v --no-index backend/.env ai-service/secrets.toml debug.log
git diff --cached --name-only --diff-filter=ACMR
git ls-files
git log --all --oneline --decorate
```

Run the repository's secret scanner against the staged content and every ref planned for publication. Keep any detected values out of shared logs. The release review records the scope of the local prepublication scan.

The longer, progress-monitored pull completed the layer and built the application image. Reuse the cached digest if it is present. In a separate staging project, use `docker compose -f compose.yaml -f compose.fpm.yaml -f <loopback-override.yml> -p <isolated-project> up --build --wait --wait-timeout 125`. Use synthetic credentials and an unused loopback port in the override. Check `/api/readiness` through the frontend and run both smoke scripts from step 4. In the historical Caddy FastCGI control, a PHP-FPM 403 for `/app/public` indicates a missing `split .php`. In the current nginx gateway, confirm the FastCGI script filename is `/app/public/index.php`. [Successful build](artifacts/knowledge-verify-b8b24b2e1b/fpm-progress-and-build.log)

Keep the private gateway's `fastcgi_ignore_client_abort off`, `fastcgi_buffering off` and `fastcgi_next_upstream off` settings. Keep `HTTP_PROXY` blank at the FastCGI boundary so a request header cannot set it in PHP. Validate the claim, heartbeat and final timestamps independently after any proxy change. Use a locally trusted test CA and separate Compose project for fixture runs. The older Caddy FastCGI configuration is useful for reproducing the disconnect regression. [Gateway comparison](RELEASE-REVIEW.md#passive-client-disconnect--10-december)

Keep the FPM master process-control timeout aligned with the request termination limit and shorter than the container stop grace period. The tested values are 175 seconds for both FPM limits and 180 seconds for the container. Test a SIGQUIT drain with an active synthetic stream, check the persisted cited final answer, then restart and check readiness. Test disconnect separately by closing a real client socket before and after a provisional claim. Verify independent provider socket closure within the 12-second local threshold, absence of an incomplete saved turn, and a successful same-UUID replay. The fixture runner can repeat these checks against the existing isolated candidate with `python artifacts/knowledge-verify-b8b24b2e1b/verify-disconnect.py --gateway nginx --final --reuse`. [Fixture and evidence](RELEASE-REVIEW.md#passive-client-disconnect--10-december)

1. Record the Linux distribution, kernel, container engine version, image digests, application revision, environment and volume layout. Use the runtime versions declared by the Dockerfiles and CI, currently PHP 8.5, Python 3.14, Node.js 24 and PostgreSQL 17.
2. Inject `APP_KEY`, `AI_SERVICE_TOKEN`, `POSTGRES_PASSWORD` and approved provider keys through protected deployment configuration. Keep `APP_DEBUG=false`. Use independent staging credentials, set restrictive permissions on secret files and confirm they are absent from build contexts, image layers, logs and frontend assets. Preserve the application key securely with the recovery materials. Rotate provider keys and the paired service token in a coordinated rollout if exposure is confirmed.
3. Run `docker compose config --quiet`, then `docker compose up --build --wait --wait-timeout 120` in the isolated staging project. Inspect container health and the exit status of the migration command. Confirm PostgreSQL schema, upload volume write permissions, SQLite index readiness, parser socket permissions, the approved malware scanner and real Arabic and English OCR. Keep the index on a local persistent volume with one FastAPI instance until concurrency and recovery checks support another topology.
4. Run `python scripts/evaluate.py` and `python scripts/evaluate_organizations.py` against the loopback frontend in local mode. Restart the API, AI service and worker in staging. Verify existing users, uploads, access restrictions and citations, then exercise an indexing job across a controlled worker restart. Run approved, budgeted provider smoke tests separately using synthetic documents.
5. Before enabling public access, replace the Laravel development server with a supported production HTTP runtime and verify its worker and session behavior. Route only the public frontend through the TLS ingress. Keep the Laravel origin, FastAPI, PostgreSQL, uploads and index off public interfaces. Restrict direct access to trusted service peers and preserve the authenticated internal service boundary. Confirm that production-domain requests, forwarded headers, size limits, timeouts and same-origin API behavior are correct. Review cookie, CSRF and CORS settings against the actual authentication mode. Rehearse certificate renewal and verify HTTPS, redirect and header behavior from the public side of staging.
6. For direct spreadsheet reports, install the pinned Python requirements and the DejaVu font package from the AI Dockerfile. Deploy the updated FastAPI and parser together. Verify a multipage report download, followed by a grant revocation during report generation. On Linux also run `python -m pytest -q -rs ai-service scripts/test_local_backup.py scripts/test_benchmark.py` and record the Poppler and Tesseract versions, parser socket ownership, private upload permissions and owner-only permissions for any local secrets file.
7. Check `python --version`, `tesseract --version`, `tesseract --list-langs`, `pdftoppm -v`, and `fc-list : family | grep -i dejavu` on the isolated Linux test host. Confirm both `eng` and `ara` and verify `stat -c '%a %U:%G %n'` on the parser socket, test secrets file, and private upload directory without reading or printing credentials. The automated OCR fixtures check English and Arabic scanned PDFs. Confirm an Arabic upload is indexed with its source page in the staging stack.

## Back up and restore

1. Schedule a quiet period. Stop upload and mutation traffic, drain in-flight indexing and pause the workers and scheduler. Verify the queue state and record the snapshot time and application revision.
2. Take a matching PostgreSQL custom-format dump, private-uploads snapshot, SQLite index snapshot and required environment configuration inventory. Keep secrets in encrypted protected storage separate from the data archive. Use approved encrypted, access-controlled storage and record checksums, backup retention, and the relationship between the artifacts.
3. Restore the set to fresh isolated volumes at matching versions. Check archive integrity before loading it. Restore the PostgreSQL dump to an empty staging database with errors treated as fatal. Restore the uploads and index with the required owner and permissions. Start the matching application with staging-only ingress. Disable outbound provider processing unless the fixture run has approval.
4. Compare database and index counts with the backup manifest. Check named synthetic users, organization grants, active and archived revisions, private files, citation locations, and deletion state. Re-run the personal and organization smoke tests. Verify that the deployment cannot accidentally attach the restored environment to production provider or tenant traffic.
5. Record time from restore start to usable service, the newest recovered transaction time, and any artifacts or transactions lost. This review has no measured target restore time or data-loss result.

### Local Docker qualification

The complete local recovery drill used the original stage and a separate `knowledge-verify-b8b24b2e1b-app-restore` project. The restored frontend bound to `127.0.0.1:13000`. The harness paused mutations and workers, checked for an empty queue, and dumped PostgreSQL together with a private uploads archive, an SQLite backup of the index, and nonsecret settings. It verified SHA-256 hashes before restoring to fresh volumes. Both synthetic accounts signed in, the restored grants and workspace records matched, the answer cited the expected version, and the index audit checked seven documents with zero mismatches. Application recovery took 23.896 seconds and the checked fixture lost no committed records at the snapshot boundary. The provider keys were absent. [Recovery evidence](artifacts/knowledge-verify-b8b24b2e1b/full-app-recovery-final/result.json)

When npm reports success, load the native SWC and Sharp modules before counting the frontend build as qualified. If an optional native module was omitted during a slow fetch, verify its tarball against the lockfile integrity value and seed an offline cache. The original Linux npm install passed independently, and the image built with the verified native cache. Use `docker compose up --no-build --pull never --wait` with the matching already qualified local images to avoid repeating those transfers.

Use `scripts/staging.Caddyfile` for a loopback TLS drill. On a ready stage, attach the proxy to the isolated frontend network and publish only `127.0.0.1:8080` and `127.0.0.1:8443`. Request `https://localhost:8443` so the TLS hostname matches the certificate. Trust the local test CA with an explicit CA file for the client process. Keep the application and host trust stores unchanged. The isolated fixture passed the redirect, HTTPS headers, progressive NDJSON, disconnect and retry. The full Laravel, Next.js and FastAPI chain passed HTTPS readiness, same-origin API security, local-mode status, heartbeat and final citation, and a repeated turn without duplicate saved messages. Provider-mode cancellation and timeout recovery through that full chain still need their own drill.

For slow builds, inspect `docker buildx history ls`, `docker system df` and `docker stats --no-stream`. Registry fetches in the isolated npm install completed slowly while CPU and memory use stayed low. Check package fetch progress before interrupting the active build. `--wait-timeout` covers service readiness after the build. Keep a separate bound for the build or observation window, and retain any completed image or volume.

Check `docker info --format '{{.OSType}}/{{.Architecture}} {{.ServerVersion}}'` before resuming. If Docker Desktop is stopped, start it and wait for the Linux engine to respond. Reuse the prior staging project and preserve its volumes. The 9 December frontend lockfile repair addressed platform-specific Sharp dependencies discovered by the clean Linux install.

The first authorized pull used project `knowledge-verify-b8b24b2e1b`. If a previous attempt is still running, check its status before starting another stack on the same loopback port. `docker ps -a --filter label=com.docker.compose.project=knowledge-verify-b8b24b2e1b` lists only that staging project's containers. This inspection does not require the staging credentials.

Open a PowerShell session at the project root with access to Docker Desktop. Use the unique project name printed below for all subsequent commands. The standard Compose frontend binds only to `127.0.0.1:3000`. Verify this port is free before starting. Use a single shell so the generated synthetic credentials remain available to Compose, and close that shell when finished. The explicit environment file prevents Compose from reading the development `.env`.

```powershell
$stage = 'knowledge-verify-' + [guid]::NewGuid().ToString('N').Substring(0, 10)
$proof = Join-Path 'artifacts' $stage
New-Item -ItemType Directory -Path $proof | Out-Null
$stageEnv = Join-Path $proof 'isolated.env'
Set-Content -LiteralPath $stageEnv -Encoding Ascii -Value @('OPENAI_API_KEY=', 'GEMINI_API_KEY=', 'GOOGLE_API_KEY=', 'CLAMD_HOST=')
foreach ($name in 'OPENAI_API_KEY','GEMINI_API_KEY','GOOGLE_API_KEY','CLAMD_HOST') {
  Remove-Item Env:$name -ErrorAction SilentlyContinue
}
$env:APP_KEY = 'base64:' + [Convert]::ToBase64String([guid]::NewGuid().ToByteArray() + [guid]::NewGuid().ToByteArray())
$env:AI_SERVICE_TOKEN = [guid]::NewGuid().ToString('N')
$env:POSTGRES_PASSWORD = [guid]::NewGuid().ToString('N')
$env:AI_MODE = 'local'
$env:APP_ENV = 'local'
$env:DOCUMENT_SCREENING_MODE = 'synthetic-local'
$env:REQUIRE_MALWARE_SCAN = 'false'
$env:OPENAI_BASE_URL = 'https://api.openai.com/v1'
$compose = @('compose', '--env-file', $stageEnv, '-p', $stage)
docker @compose config --quiet
if ($LASTEXITCODE) { throw 'Invalid staging configuration' }
docker @compose up --build --wait --wait-timeout 180
if ($LASTEXITCODE) { throw 'Staging services failed to start' }
docker @compose ps
docker @compose exec -T api php artisan migrate:status --no-interaction
docker @compose exec -T parser tesseract --list-langs
docker @compose exec -T parser stat -c '%a %U:%G %n' /run/knowledge-parser/parser.sock
docker @compose exec -T api stat -c '%a %U:%G %n' /app/storage/app/private
docker @compose exec -T ai python -c "import httpx; assert httpx.get('http://127.0.0.1:8001/ready').status_code == 401"
python scripts/evaluate.py
python scripts/evaluate_organizations.py
docker @compose restart ai worker
docker @compose up --wait --wait-timeout 120
docker @compose exec -T api php artisan documents:audit-index --no-interaction
```

To run the complete Python suite, use the built AI image and mount a read-only copy containing only source and synthetic fixtures. Pytest is already pinned in the image's requirements. The test container runs without a network. The test copy excludes environment files, credentials, artifacts and runtime data.

```powershell
$image = docker @compose images -q ai | Select-Object -First 1
$testSource = Join-Path $proof 'linux-test-source'
New-Item -ItemType Directory -Path "$testSource/ai-service", "$testSource/scripts", "$testSource/samples" | Out-Null
Copy-Item ai-service/*.py "$testSource/ai-service/"
Copy-Item scripts/*.py "$testSource/scripts/"
Copy-Item samples/*.json "$testSource/samples/"
$sourceMount = 'type=bind,source=' + (Resolve-Path $testSource).Path + ',target=/source,readonly'
docker run --rm --network none --mount $sourceMount --entrypoint sh $image -ec 'mkdir /tmp/tests; cp -r /source/. /tmp/tests/; cd /tmp/tests; python -m pytest -q -rs ai-service scripts/test_local_backup.py scripts/test_benchmark.py'
```

The run must identify both OCR cases separately. A passed Windows test or an installed language package does not establish Arabic OCR on Linux. For the restoration rehearsal, preserve the stage volumes until the matching database dump, index, uploads and configuration have been validated in the independent restore project. Use `docker @compose stop` once evidence is captured. That stops this project without removing any volume.

## Operate and roll back

- Sample the isolated stage with `python scripts/staging_monitor.py --project knowledge-verify-b8b24b2e1b --inbox artifacts/knowledge-verify-b8b24b2e1b/monitor/alerts.jsonl --samples 10`. The monitor checks the stage's loopback frontend mapping and emits state changes and bounded counts to the local file. It delivered a local unknown-state event during the Docker outage. Production routing and controlled application-level fault drills remain unverified.

- Monitor Laravel liveness at `/up`, dependency readiness at `/api/readiness`, and FastAPI internal liveness and authenticated readiness from the private network. Track queue age and failure counts, provider error rates, request latency, index disk pressure, CPU and memory, cost and backup freshness. Set alert thresholds from staging load and the approved business budgets. Record the on-call owner and verify alert delivery.
- Correlate Laravel and FastAPI events by request ID. Share safe error categories and timings. Exclude prompts, excerpts, credentials and private document names from operational incident reports.
- After a budget-approved synthetic stream, correlate `knowledge.chat_stage`, `rag.stage`, `rag.provider_attempt`, `rag.provider_headers`, `rag.provider_first_delta` and `rag.provider_stream`. Record attempt counts, the phase where a timeout occurred, and whether usage arrived. A header or first-delta timer includes provider wait time. Missing usage must remain unreconciled until supported by billing evidence. Confirm the proxy forwards idle stream heartbeats without buffering and test a disconnect during upstream generation separately from a disconnect during query embedding.
- After fresh approval, run `python scripts/evaluate_live_rag.py --cancellation-only --output artifacts/targeted-cancellation`. The command creates its own fixture workspace and caps the number and conservative reservation of upstream calls. Correlate the retrieval, pre-claim and active-stream probes with request IDs before assigning a result. A probe closed before a token is exposed to the client is not proof that no upstream token was generated.
- Use a cache store shared by Laravel HTTP workers so the per-turn lock prevents overlapping provider submissions. The FastAPI lease coordinates processes sharing the same local SQLite index. Do not place the index on a network filesystem or point different AI hosts at independent copies. Keep the deployed topology on one index host until production-like load, recovery and storage behavior are measured.
- For an interrupted job, inspect `php artisan documents:recover-indexing`, then use `php artisan documents:recover-indexing --apply` when appropriate. It marks expired Laravel attempts failed. Retry through the authorized document action, which advances the generation. A stale FastAPI worker cannot publish after lease expiry, a newer generation claim, or a committed tombstone. Never clear tombstones or leases manually on a running system. Review persisted uploads and the index before restoring service if database and index histories diverge.
- With writes paused, run `php artisan documents:audit-index`. Continue with `--after=<last ID>` until a batch checks zero rows. A mismatch exits with status 1 and reports only the document ID. Verify the matching private upload and its version before an authorized reindex. The audit compares generations and chunk counts for the currently configured embedding model. It does not scan for orphan index rows or verify individual vector values.
- For a release regression, stop mutations, pause workers, and assess migration compatibility before reverting images. Keep the corresponding database, uploads and vector index together. Restore a matching snapshot to isolated volumes and verify it before switching traffic. Record rollback duration and accepted data loss.

## Evidence required before GO

Docker Desktop and Ubuntu WSL2 are available on the development workstation. The production AI image on Python 3.14.10 passed 144 tests with zero skips. The Docker OCR smoke used Tesseract 5.5.0 with `eng` and `ara` and Poppler 25.03.0. The dependency lock uses `python-bidi` 0.6.12 for its Python 3.14 Linux wheel. A private AI/parser run verified service-token readiness and cited retrieval across an AI restart. The parser socket used mode `0666` on its dedicated volume. Keep its consumers restricted and check volume access during topology qualification.

The index-only rehearsal used SQLite's online backup API with the source AI stopped, stored a SHA-256 checksum, and copied the verified index into a fresh Docker volume. It passed SQLite integrity, cited retrieval, and cross-tenant denial. Recovery took 5.160 seconds from index restoration to successful retrieval. Use the complete coordinated procedure above to establish PostgreSQL, uploads and configuration recovery and record total recovery time and point. [Index restoration evidence](artifacts/knowledge-verify-b8b24b2e1b/index-recovery/evidence.log)

A separate component-level rehearsal used `pg_dump --format=custom --no-owner`, then `pg_restore --exit-on-error --no-owner --single-transaction` into a clean PostgreSQL 17 container. It checked the SHA-256 manifest before restoring the PostgreSQL dump, private file, vector index and synthetic settings. The restored PostgreSQL row, file and cited answer matched the single synthetic fixture. This took 7.441 seconds. Apply the complete procedure above to validate Laravel records, queue state, and application recovery. [Component recovery evidence](artifacts/knowledge-verify-b8b24b2e1b/coordinated-components/summary.json)

The indexing recovery probe verified duplicate rejection, document replacement and deletion, expired lease recovery, and recovery after killing the indexing process in an independent Docker container. Both containers used the same local volume. Laravel queue container recovery and multi-host deployment still need separate verification. [Container fencing evidence](artifacts/knowledge-verify-b8b24b2e1b/container-fencing/results.log)

For a disposable Windows-based Linux test host with administrative permission, check `wsl.exe --status` and `wsl.exe --list --verbose`. If WSL is absent, the owner can run `wsl.exe --install -d Ubuntu-24.04` from elevated PowerShell and reboot if Windows requests it. Use an approved Docker Compose installation or an isolated existing Linux VM for the multi-service drill. Run `docker compose version` inside the Linux environment before proceeding. Multi-host verification requires two isolated VM or physical hosts and a supported shared index architecture. The current SQLite index is intended for one host with a local filesystem.

Attach image build logs, migration results, parser and scanner tests, network and TLS checks, approved provider runs, representative resource and queue measurements, the restore drill record, and final authentication and tenant-isolation tests to the release review. This runbook documents the procedure. Each target step still needs recorded evidence.

## External provider activation and rollback

### Restricted qualification

Keep hosted staging in local mode until the following steps have been authorized. Use the dedicated synthetic deployment, with a database, index and private original storage isolated from production. Stop or drain the Laravel queue before changing service configuration. Confirm that the original is synthetic, that only the designated operator is a member, and that the workspace has one document and one version. Set its Laravel daily chat limit to four before arming qualification. Take a matching PostgreSQL, index and private-original snapshot with writers paused. Apply pending Laravel migrations with `php artisan migrate --force` and initialize the dedicated index with `psql -v ON_ERROR_STOP=1 -f ai-service/index_schema.sql` if needed. This change uses the existing reservation table. Verify that the FastAPI runtime role has SELECT, INSERT and UPDATE on `knowledge_index.provider_daily_reservations`.

Set identical values on FastAPI, Laravel web and all Laravel queue workers. Replace the placeholders with the verified identifiers. Select the two exact models that the test provider accounts are approved to use.

```dotenv
AI_MODE=local
AI_PROVIDER_QUALIFICATION_ONLY=true
AI_PROVIDER_QUALIFICATION_ORG_ID=<lowercase-organization-uuid>
AI_PROVIDER_QUALIFICATION_OPERATOR_ID=<numeric-owner-user-id>
AI_PROVIDER_QUALIFICATION_DOCUMENT_ID=<numeric-document-id>
AI_PROVIDER_QUALIFICATION_DOCUMENT_SHA256=<lowercase-64-character-sha256>
AI_PROVIDER_QUALIFICATION_MODELS=gpt-4.1-mini,gemini/gemini-3.1-flash-lite
AI_PROVIDER_DAILY_MICRO_USD=30000
```

`AI_MODE` and the service cap are used by FastAPI. Laravel and FastAPI require matching qualification scope. FastAPI intersects the two approved models with its configured catalog in provider mode. Supply `AI_PROVIDER_RATES` when reviewed rates differ from the built-in rates. Treat the examples as identifiers to verify, and retain the configured OpenAI embedding model. Inject credentials through protected service settings. All budget, attempt and one-reindex counters use the existing persistent index reservation table and its existing grants.

From the isolated Laravel runtime, run the inventory while provider mode is still off:

```sh
php artisan providers:qualification-inventory
php artisan documents:recover-indexing
```

Require a matching measured original hash, the designated owner, one member, one document and version, zero pending or in-flight index jobs and documents, four available chat attempts, an unused reindex, and the expected reservation balance. The inventory reads the private original to verify its bytes. It emits no original content. Run the recovery command without `--apply` for a read-only check.

1. As the designated owner, set the organization policy to the exact approved two-model allowlist, no pin, 30,000 micro-USD, and consent off. Use the authenticated `PUT /api/organizations/<organization-uuid>/provider-policy` request. The allowable body is:

   ```json
   {
     "allows_provider_processing": false,
     "provider_model": null,
     "provider_allowed_models": ["gpt-4.1-mini", "gemini/gemini-3.1-flash-lite"],
     "provider_daily_budget_microusd": 30000
   }
   ```

2. After approval for the bounded live run, set `AI_MODE=provider` on the isolated FastAPI instance and restart it. Run the inventory again. Confirm the approved catalog, unset pin, consent off and matching qualification scope before enabling consent. Leave Personal consent off. Qualification independently denies Personal processing and freezes the Personal consent endpoint.
3. Enable consent only in the designated organization with the same policy body and `allows_provider_processing: true`. Resume only its vetted test worker. Reindex the existing document once via `POST /api/documents/<document-id>/retry` with the approved organization selected. The request accepts no replacement bytes. The one reindex attempt is persistent across service restarts. A failed provider attempt can consume it. Stop when it fails and retain the ledger.
4. Wait for a compatible, ready index. Issue one approved general prompt and one approved grounded prompt for each model. Use the fixture's verified data and select only its approved document. FastAPI drops previous conversation context and denies semantic search and report generation as provider entry points for qualification. It enforces four provider chat attempts per UTC day. Laravel still counts workspace chat attempts under its usual limit. The daily reserve includes interrupted requests, query embeddings and a conservative allowance for embedding connection retries. Stay in one UTC day. Stop on an unexpected provider attempt, missing terminal result, incorrect citation or exceeded reserve.
5. For rollback, turn organization consent off with `{"allows_provider_processing":false}`, stop new submissions and pause the worker. Return FastAPI to `AI_MODE=local` and confirm readiness. Preserve the complete reservation table, including qualification attempt and reindex rows. After confirming local mode, disarm qualification on both services and restart the worker only when local processing is appropriate. Restore a matched document-generation/index snapshot or locally reindex the exact verified original and verify its citation. In-flight provider work can outlast consent revocation. Use the dedicated qualification provider credential or egress controls for an emergency stop, and reconcile the resulting charges separately.

### Reservation retention

FastAPI reserves provider cost atomically by workspace and UTC day in the shared PostgreSQL index. Qualification caps this at 30,000 micro-USD, and a lower service or workspace cap still applies. A zero cap blocks dispatch. In normal provider mode, leaving both caps unset disables cost reservation. An interrupted call retains its reservation even when usage is missing. Provider invoices and processing after disconnect are separate.

Back up the complete `knowledge_index.provider_daily_reservations` table, including qualification attempt and single-reindex entries. The SQLite vector import transfers index data only. Keep provider mode off during an index move or restore. Restore or conservatively reconcile daily reservations before resuming. If the reindex entry's history cannot be verified, keep that fixture blocked from provider reindexing. The UTC rollover resets daily counters and retains the single-reindex entry.
