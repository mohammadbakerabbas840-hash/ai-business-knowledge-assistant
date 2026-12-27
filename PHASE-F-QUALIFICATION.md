# Phase F | Local production qualification, 26 December 2026

**Decision: NO-GO.** The candidate is the strict Compose stack with the PHP-FPM overlay. The target remains 1 January 2027 at 23:59 Beirut time. An independent review and explicit release authorization are required. This is a local assessment of Phase E commit `43a552802f39229e14689c9dbb24487a3477cac1` plus the uncommitted infrastructure patch. No hosted changes or spending.

## Corrective review, 27 December 2026

**Production remains NO-GO.** These instructions supersede the original flat-bridge, automatic migration and transparent scanner routing instructions below. Use all four Compose files in order. The original staging profiles remain available for historical tests only. No hosted rollout, new service, provider activation or paid resource is authorized.

### Deployment candidate and operating procedure

Use a new, empty isolated project. Never run bootstrap against an existing staging or production cluster. Use a private environment file outside Git, mode 0600, and a separate operator-controlled route directory. Do not print resolved Compose configuration. Set APP_ENV=production, AI_MODE=local, DOCUMENT_SCREENING_MODE=required, REQUIRE_MALWARE_SCAN=true, DOCUMENT_SIGNATURE_MAX_AGE_SECONDS=86400 and the same RELEASE_REVISION everywhere. Leave provider keys absent and consent disabled. Supply APP_KEY and AI_SERVICE_TOKEN privately. POSTGRES_PASSWORD, MIGRATION_PASSWORD and RUNTIME_PASSWORD must be independent random credentials. Use 32 random bytes represented as hex for each. Set BLUE_SIGNATURE_VOLUME and GREEN_SIGNATURE_VOLUME to the names of two independently verified read-only local snapshots. SCAN_ROUTE_DIR must be an absolute trusted directory, mounted read-only to the gateway and traversable by UID 12005. Only the operator may write it. Keep service secrets out of that directory.

```sh
dc() {
  docker compose --env-file "$PRIVATE_ENV" -p "$PROJECT" -f compose.yaml -f compose.fpm.yaml \
    -f compose.qualification.yaml -f compose.scanners.yaml "$@"
}
python scripts/check_fpm_contract.py
dc up -d --wait database
dc run --no-deps --rm -T bootstrap
dc run --no-deps --rm -T migrate
dc run --no-deps --rm -T grants
dc up -d --wait scan-blue scan-green scan-gate
```

Use reviewed, prebuilt service images. Run bootstrap once without a TTY. On subsequent migrations drain every writer first and run only migrate then grants. The named database bootstrap principal remains an administrator only on the database and disposable bootstrap task. The schema owner knowledge_migrate has no administrative attributes. PHP-FPM, worker and scheduler use knowledge_runtime. The explicit SQL list omits migrations, limits event tables to insert and select, and grants usage only on corresponding sequences. Update the list alongside future migrations. All three application processes share this role. Application tenant controls still apply. Keep database container access tightly restricted. Local Unix administration inside this lab used the stock Postgres image's trusted local socket. Actual application connections authenticated over TCP. Use separate read-only monitoring credentials in production. Do not copy the original staging monitor's database administrator access to a hosted agent.

**Scanner promotion.** Keep the role of the operator separate from AI. The former transparent TCP template is retired. The new gateway reconstructs only PING, VERSION and length-framed INSTREAM, one command per connection. It never forwards client-selected management commands. There is no management listener. Use trusted operator access to the inactive container for maintenance. The gateway accepts 16 clients with a 14-second deadline, a 12 MiB aggregate stream cap and 64 KiB maximum frames. AI retains its own stricter admission and deadlines. Slot networks are internal and separate. Do not join application containers directly to either slot network.

1. Use the credential-free qualification command below against scan-blue on `${PROJECT}_blue` or scan-green on `${PROJECT}_green`. Confirm repeated PONGs and two successful clean and detection checks with identical serial and epoch. Compare them against the official immutable snapshot and the last approved values. Refuse any downgrade, clock discrepancy or expired signature. Record the highest accepted pair durably outside the route directory.
2. Serialize all promotions. Set SLOT to blue or green and SERIAL and SIGNED_AT to verified decimal fields. Write exactly one line, e.g. using the commands below. Never reuse example or expired metadata. The gateway verifies the selected slot's actual serial and signature timestamp and its age before admitting each operation. The operator owns the anti-downgrade check. A writable route file or Docker administrator is outside this trust boundary.

```sh
umask 022
tmp=$(mktemp "$SCAN_ROUTE_DIR/.route.XXXXXX") || exit 1
printf '%s %s %s\n' "$SLOT" "$SERIAL" "$SIGNED_AT" > "$tmp" &&
  chmod 0644 "$tmp" && mv -f "$tmp" "$SCAN_ROUTE_DIR/active"
```

3. Run the same qualification via scan-gate on `${PROJECT}_scan`. Check AI and Laravel readiness, then reopen access. Existing requests retain their selected slot. Drain old connections before stopping a slot. Pause upload and indexing writers across different serials because the application's before/after metadata must match. Never redirect an in-flight scan. If the probe fails, stop admission. Requalify before restoring an approved route. Preserve quarantine on outages.

```sh
dc up -d --wait api worker scheduler
python scripts/check_parser_isolation.py --project "$PROJECT"
dc exec -T php php artisan documents:audit-index --no-interaction
```

For maintenance stop new work, drain current jobs, stop scan-gate first and then stop scan-blue and scan-green. Both engines exited 137 on the initial simultaneous stack stop, with Docker reporting no OOM. Their exact termination cause was not traced. With the gateway stopped first and 40 s allowed for engine termination, both exited 0 in 2.084 s in the repeat. Preserve the separate 14 s gateway request and 20 s gateway shutdown bounds.

The web network contains Nginx and its allowed caller. Nginx alone has a read-only mount of the FastCGI socket (0660, UID 33, GID 101). PHP no longer listens on TCP. SQL joins the database and Laravel processes, processing joins PHP and worker to AI, and the scheduler has neither an AI route nor an internal token. The parser remains networkless. The private index volume is local. No index DSN was needed. A remote index would need a separately restricted network, verified TLS and a dedicated index role, never attachment to Laravel SQL. The qualification overlay deliberately has no general backend egress. Remote R2 and provider destinations require a separately reviewed egress design. This lab cannot qualify them.

**Restore.** Quiesce and hash the stopped snapshot as described below. For a new target run bootstrap, restore the custom dump as knowledge_migrate with no owner or ACL and a single transaction, then run migrate and grants before starting writers. Verify every file digest and table count. The lab used pg_dump and pg_restore inside the database container. The application used fresh service and DB credentials and the matching synthetic APP_KEY. Only return to the source after fencing restored writes. Do not revert to the insecure network or unfiltered scanner configuration.

### Corrective evidence and limitations

- PostgreSQL 17 applied 31 migrations. Repeating bootstrap against populated schema failed safely. All three runtime identities were denied ten prohibited statements each with SQLSTATE 42501, including role creation, role switching, DDL, temporary tables and migrations access. The denial probes used transactions. Against actual IPs, AI could not open Laravel SQL, either PHP address on 9000, either scanner engine or Nginx. Nginx reached PHP via socket. Laravel and the worker reached authenticated AI. Unauthenticated AI readiness returned 401. This is service isolation on one Docker host, without protection against a host administrator.
- FreshClam obtained official serial 28223. Prior serial 28222 was already 94,824 seconds old at the check. The gateway rejected absent, stale and mismatched routes. An open INSTREAM completed across each direction of a same-serial cutover and no old socket remained. Real two-fresh-serial rotation remains open. During an offline route, Laravel readiness went 200 to 503 to 200. Cached ingestion and spreadsheet requests returned 503 during the outage and succeeded after recovery. EICAR caused persistent quarantine and download denial. A duplicate queued reconciliation produced one job and preserved quarantine.
- [Caddy v2.11.9](https://github.com/caddyserver/caddy/blob/v2.11.9/modules/caddyhttp/reverseproxy/reverseproxy.go#L683-L689) emits 499 when proxy work is canceled. The [body deadline](https://caddyserver.com/docs/caddyfile/options#timeouts) was 30 seconds. The authenticated test held the TLS connection open after 1.5 MB of an incomplete body. It received 499 after 31.614 s, consistent with read-deadline cancellation. The status alone cannot distinguish a timed-out upload from a user disconnect. No response remapping. A private 64 MiB tmpfs now bounds Nginx client body storage. Usage was 0, then 1,464 KiB, then 0. No new document existed and the next authorized upload succeeded. The private FastAPI path separately returned 408 at 12 s, 503 on saturation and 413 for oversized chunked content. Two real spools and both permits were recovered. Both routes rejected malformed data with 400. The outer Laravel form validation returned 422. Actual client compatibility with non-standard 499 still needs target review.
- Final loopback TLS timing fixture produced a claim at 2.144 s and a final event at 7.520 s. The simulated 504 recovered and passive disconnect propagated in 1.232 s. Retry and replay remained idempotent. No live model or public ingress was used.
- Both reference phrases matched with the scoped Arabic-first setting. English-first, Arabic-first and an isolated Arabic-first single-block segmentation experiment each matched 7/10 supplementary lines. The same two omissions and one ordering issue remained. No global OCR change.
- A quiesced 9.020 s backup included 11 uploads, one local index file, nonsecret infrastructure configuration and a logical dump. The restore matched the selected PostgreSQL counts at 16.028 s, reached readiness at 115.810 s and completed business checks at 129.294 s including cold scanner startup. Verified tenant denial, grants, two versions, original bytes, shared citation, discussion, review, notifications, keyword retrieval, cited chat, quarantine and new worker ingestion. Ready-document audits had zero mismatches across 10 then 11 records. This bounded forward audit does not prove absence of orphan index entries. No off-host or production recovery target was tested.
- Offline Linux focused suite 59 passed, one existing Starlette warning. A 15-test subset passed again. No full release certification. [Pillow's advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) still affects 13.0.0. On 27 December PyPI returned no 13.1.0 files and [upstream](https://pillow.readthedocs.io/en/latest/releasenotes/13.1.0.html) still marked it unreleased. No audit waiver, fresh passing audit or dependency change.

## Original Phase F evidence, 26 December

The following historical observations describe the first rehearsal. The corrective procedure above replaces the old deployment and promotion sequence.

## What was exercised originally

Docker Desktop Engine 29.10.1 on x86-64 WSL2 Linux 6.18.58.1, 16 logical CPUs and 8,168,280,064 bytes available to Docker. Internal bridges, loopback-only Caddy with a private temporary test CA, Nginx, PHP-FPM, PostgreSQL 17, worker, scheduler, FastAPI, an isolated parser, real ClamAV and private named volumes. The PHP app sources and packaged Python modules matched checkout hashes after newline normalization. The source lab also mounted a read-only stream timing fixture. The restored lab used the unwrapped AI image. No provider calls. Phase F did not run Next.js, remote object storage, hosted pgvector, a public proxy, native ARM or a second physical host. The single-service Render runtime is separate.

| Gate | Evidence and decision |
| --- | --- |
| Strict policy | PHP-FPM previously omitted all six qualification variables inherited elsewhere. After the fix, `python scripts/check_fpm_contract.py` verifies propagation and secret boundaries with synthetic markers. Run it with current Compose v2 supporting !reset and !override. It does not read hosted settings. |
| Private authorization | No published backend ports in the lab. Internal readiness without authentication returned 401. The bearer revoked by logout was denied. Clean SHA-256, tenant denial, citations, sharing, discussions and notifications passed. EICAR stayed quarantined with no ordinary retry, duplicate or original download bypass. |
| Isolation | Landlock ABI 7, seccomp filter mode 2, no effective capabilities, no-new-privileges. Parser 12001 and AI 12002 shared group 12003, 0750 directory, 0660 socket, AI mount read-only. UID 12004 denied by filesystem or peer check even with the shared group. Parser had only its socket volume, restricted temporary space and no application credentials or external network. |
| Network and database | **Original profile blocked.** The shared app bridge let AI establish TCP connections to PHP 9000 and database 5432 without credentials. This establishes reachability only. The Compose database user was a superuser. Internal bridges alone cannot enforce least privilege. |
| Transport | TLS 1.3 and hostname verification, private/no-store, unauthorized 401, sensitive paths 404, two malformed authenticated uploads 422, 12 MiB plus one byte 413. Claim at 2.104 s, heartbeats then final at 7.226 s. Injected 504 and passive disconnect both left zero saved questions before retry. Disconnect reached the local timing generator after 2.426 s. Retry persisted one question. Replay reused the final message. No inference about real provider billing. |
| Monitoring | Upload capacity now uses PHP in the FPM variant. Regression before fix 1 failed, 2 passed. After fix 3 passed. Live worker stop generated a local alert, repeat suppressed, restart generated recovery. Queue and indexing counters each recorded the intentional rejected document. Frontend and external application status stayed unknown. No external alert delivery claimed. |
| Dependency audit | **Blocked.** Locked pip-audit returned one finding, Pillow 13.0.0 CVE-2026-137940. The [advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) names 13.1.0. [Upstream](https://pillow.readthedocs.io/en/latest/releasenotes/13.1.0.html) lists it unreleased and [PyPI](https://pypi.org/project/pillow/) had no 13.1.0 distributions. Obtain separate approval when published, verify provenance, rebuild, repeat all audits and affected tests. No suppression or dependency changes. |

### Edge qualification

The working TLS probe routed directly to Nginx, then FastCGI. Retain the fixed front controller, empty HTTP_PROXY, disabled retries/buffering, disconnect handling and 3/15/178 s FastCGI connect/send/read limits. These are transport limits. The 504 was a simulated application timeout. The withheld Expect body exceeded the initial 10 s client observation window. The separate Caddy test with 10 s headers, 30 s body and 12,582,912 byte cap returned **499** after 30.534 s. This failed the expected-status assertion. A separate observation reproduced 499 at 30.502 s with readiness 200 before and after. Confirm that the target edge terminates slow uploads deterministically, maps incomplete requests appropriately and recovers. Retest chunked bodies, Next.js routing, HTTP/2, secure headers, CORS, revocation, Stop and idle timeouts on the final ingress. Preserve NDJSON through the final event and positive flush intervals. Do not expose the private scanner, FastCGI, Docker daemon or internal APIs.

## Scanner baseline and credential-free qualification command

ClamAV 1.4.7, official image digest `sha256:e52e6f2993b54546561fc1f574e5ceba98c05f1b09fc74471f54297cabb3f89b`, serial 28222 signed 26 December at 06:27:06 UTC. Age at the rotation start was 49,703 s. The active daemon accepted RELOAD, then PING timed out five times, VERSION twice and authenticated AI readiness failed three times around seconds 31?36. The parser had no failed probes. A direct signature read raised TimeoutError. The original Laravel baseline over-sampled the rate-limited route and cannot isolate the cause of those HTTP failures. The evidence identifies scanner responsiveness during reload. It does not establish the internal ClamAV lock involved.

Use two independently qualified slots during updates. Keep the scanner network internal, dedicated and unreachable from clients. Route AI only to the private TCP gateway. In production separate its front and back networks, restrict outbound destinations, prevent unauthorized management commands and use a separate, narrowly authorized updater. The lab shared one scanner bridge for instrumentation. The gateway provides routing, not command authorization.

1. Provision a verified, versioned signature snapshot in a new directory using official FreshClam updates and UTC clock synchronization. Do not mutate or auto-reload the serving slot's database. Alert before 20 h and stop promotion on future timestamps, downgrade, unknown provenance, or age over 86,400 s. Keep the age policy identical across PHP and AI. If no valid slot remains, remain unavailable.
2. Start the spare with its own immutable snapshot mounted read-only, isolated temporary space, non-root clamav, no capabilities, no-new-privileges, 2 CPUs, 4 GiB memory, PID ceiling 96 and 128 MiB tmpfs. Test settings used two threads, queue 8, StreamMaxLength 12M, MaxFileSize 32M, MaxScanSize 100M, AlertEncrypted and AlertExceedsMax. Verify current support and signatures on the target.
3. The image probe used localhost resolving to ::1 against an IPv4-only listener. It failed while IPv4 returned PONG. For that listener use the tested Docker health command below with interval 5 s, timeout 3 s, three retries and 90 s startup grace. Docker reported healthy in a fresh instance. This is liveness only.

```sh
printf 'nPING\n' | nc -w 2 127.0.0.1 3310 | grep -qx PONG
```

4. Require three consecutive live responses plus two matching qualifications using a disposable, credential-free AI image with already verified local image ID and private network. Run against the candidate name, then the gateway name. Compare serial and timestamp to the verified snapshot and previous slot. The probe checks the strict policy, signature age, a synthetic clean scan, the standard harmless detection pattern and stable metadata.

```sh
docker run --rm -i --pull never --network "$SCAN_NETWORK" --read-only --cap-drop ALL \
  --security-opt no-new-privileges -e CLAMD_HOST="$CANDIDATE" \
  -e DOCUMENT_SCREENING_MODE=required -e REQUIRE_MALWARE_SCAN=true \
  --entrypoint python "$AI_IMAGE" - < scripts/qualify_scanner.py
```

The same-serial rehearsal routed to a clean spare, reloaded the inactive slot, then routed back. The reload message appeared at 34.66 s, qualification completed at 45.64 s. Across 88.759 s there were zero failed samples in 1,081 PING, 965 VERSION, 341 parser, 443 authenticated AI and 30 Laravel probes. No assurance of uninterrupted availability, updating across real serial changes or independent gateway redundancy. No changes to scanner deadlines or fail-closed checks.

## Recovery and rollback

1. Freeze writes, stop the scheduler and ingress, drain worker leases and reconcile all pending revocations. Confirm no pending or processing documents, queue entries or other writers. Stop PHP and AI cleanly. Verify any failed jobs against the incident list. Do not replay stale jobs blindly.
2. At one write barrier capture PostgreSQL using `pg_dump -Fc --no-owner --no-acl`, private uploads, the complete stopped index volume, versioned nonsecret configuration and image identities. Preserve encryption keys, role grants and recovery credentials separately. For object storage record immutable object version IDs and digests. For an external index capture its consistent database as well. Encrypt and authenticate the off-host copy and rehearse loss of the primary. The local experiment used unsigned SHA-256 manifests and no external copies.
3. Reject missing files, path traversal, special files or any checksum mismatch. Create an empty separate project and volumes on isolated networks. Install compatible role grants, restore with `pg_restore --single-transaction --exit-on-error --no-owner --no-acl` and validate table counts before opening access. Restore only verified files under the expected identities (uploads 33, index 12002). Compare every file digest. Reissue DB and service credentials. Restore APP_KEY from the independent key backup. Never restore over the source.
4. Verify the parser, ClamAV, AI, PHP, then Nginx readiness. Test `php artisan documents:audit-index --no-interaction`, ACLs, version history, original bytes, search, citations and quarantine before enabling writes. Resume one worker and scheduler only in the selected environment. Check one new synthetic scan, index and download and audit again.
5. Drain the edge before changing routes. First hot network move timed out at 8 s. A cold restart raced TLS startup, then retaining the old test CA failed certificate verification because /data was temporary. Using a fresh proxy process, the trusted per-instance public test CA from Docker and hostname verification returned readiness 200 on original, recovery and original again. Persist the real certificate state securely. Verify trust and listener readiness before switching traffic. Prevent split brain by fencing the other site's writers. Upon rollback after writes, reconcile the newer data first. Never roll back across incompatible screening, parser or schema contracts.
6. Keep exact image digests for a compatible known-good revision and rehearse a code rollback separately. The rehearsal switched the same release between isolated datasets. It did not demonstrate cross-version downgrade or restore of production storage.

**Observed recovery point.** PostgreSQL snapshot with 11 users, 2 organizations, 4 memberships, 2 grants, 7 documents, 8 conversations, 16 messages, 2 shares, 2 comments, 1 review and 16 notifications. Zero queued jobs and one expected failed job. Seven uploads and the private SQLite index matched. Truncation and a missing archive were rejected. The quiesced backup finished after 8.631 s and the source was back after 26.369 s. Restore to database counts took 12.714 s, readiness 46.530 s and verified business recovery 57.110 s including a new worker upload. Index audits were 6/6 and 7/7 eligible records. Zero missing checkpoint rows. No general production RPO or RTO derived from this small, warm-image rehearsal.

## OCR and capacity

Tesseract language order affected recognition of the identical synthetic scanned Arabic page in both the direct engine and protocol-3 path. At 36 pt English-first introduced a Latin token and a spurious number. With `OCR_LANGUAGES=ara+eng` on both parser and AI, both English and Arabic reference phrases matched over the socket. Both orders got 7/10 additional exact normalized phrases, with two omissions and a mixed-script order discrepancy. Separate raster-size probes also showed missed Arabic lines and a misread English number. No change to the shared default. Qualify the language order on representative bilingual material and require source review for numeric or low-quality scans. Test the scoped override with `python scripts/check_parser_isolation.py --project "$PROJECT"`.

With the Arabic-first setting, concurrent English OCR ingestion, PDF export and readiness took 4.798/3.488/0.194 s. Arabic took 3.945/2.673/0.083 s. Both uploads and exports returned 200 and the PDFs had the expected file signature. This does not certify typography or calculation accuracy. No OOM kills in these sampled scanner, parser or AI cgroups. Observed component peaks in MiB included scanner 2,093 during reload, spare 958, parser 253, AI 172, PHP 49, worker 40, scheduler 99 and PostgreSQL 126. These are separate cgroup high-water marks. They exclude Next.js and realistic traffic. Cold scanner PONG took 31.2?42.9 s in three starts, with about 35?49 CPU seconds each.

## Deployment gates and cost choices

- [ ] Verify the exact image set on a supported native Linux host. Prefer x86-64, cgroups v2, seccomp filtering, effective [Landlock ABI](https://docs.kernel.org/userspace-api/landlock.html) >=6 and working Unix peer credentials. Require the live isolation checks. No fallback, added privileges, writable host cgroups or Docker socket. Keep parser 2 CPUs, 1 GiB, 80 PIDs and 96 MiB restricted temporary storage. Keep strict protocol 3 and authenticated service readiness.
- [ ] Begin load qualification at 4 or more vCPUs and 16 GiB with SSD storage. Budget 4 GiB per live [ClamAV](https://docs.clamav.net/manual/Installing/Docker.html) slot during rotation and 1 GiB each for parser and AI. Size storage for the OS, images, both signature copies, all document versions, database, WAL, indexes, logs and a complete independent restore with working headroom. Measure queue latency and concurrent load before setting capacity. No measured minimum or availability guarantee.
- [ ] Use a separate migration principal and a non-superuser runtime role on PostgreSQL. The stock overlay migrates at PHP startup. Separate this step before reducing runtime privileges. Block all paths to FastCGI except Nginx, restrict SQL to approved clients, isolate management and allow only required private flows. Enforce by listener binding or network policy, then prove denials. Use verified TLS for remote services. Avoid publishing private services. Keep all providers off and consent disabled absent separate approval.
- [ ] The local volumes are single-host. Configure private, versioned, encrypted object storage through the existing storage adapter, scoped API and worker permissions, integrity verification and retention. The base Compose profile does not provision R2, the scanner or its update system. Qualify remote SQL, index, bucket and backup access separately. Supply secrets at runtime. Verify public DNS, TLS renewal, HSTS, strict origins, authenticated requests, final proxy path and browser acceptance.
- [ ] Alert independently on signature age and engine responsiveness, parser latches, end-to-end readiness, failed or stalled jobs, revocation backlog, storage pressure, memory, saturation, error rates, backup age and spend. The staging monitor counts failed documents including detections. Docker CPU percentages count cores. Its PHP state is process status. Use real readiness, an external watchdog and tested redacted alert delivery. Retain mandatory security audits, full CI, manual bilingual accessibility and authorized live-provider checks as separate gates.

| Option | Planning cost and constraints |
| --- | --- |
| Local or owned Linux | $0 new purchases in this phase. Existing hardware still requires power, connectivity, reliable backups and administration. |
| [Oracle A1](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) | 1,500 OCPU-hours and 9,000 GB-hours monthly, about 2 OCPUs and 12 GB ARM plus 200 GB eligible block storage shared with boot. Below the proposed starting envelope. Native ARM and kernel support unqualified. No guaranteed free production fit. |
| [DigitalOcean example](https://www.digitalocean.com/pricing/droplets) | Shared 8 vCPU, 16 GiB, 320 GiB plan listed at $96/month. Verify host kernel, region, sustained CPU, storage and network limits first. Backups, taxes, domain, optional managed SQL and service consumption are separate. |
| [R2 Standard](https://developers.cloudflare.com/r2/pricing/) | Free allowance includes 10 GB-month, 1 million Class A and 10 million Class B operations monthly. New pay-as-you-go subscriptions from 1 January 2027 list $0.0185/GB-month beyond the allowance. Confirm billing terms, operations and retained-version costs before provisioning. |

Pricing references checked 26 December 2026. No target or purchase selected.
