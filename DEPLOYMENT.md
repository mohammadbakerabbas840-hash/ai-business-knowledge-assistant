# Version 1.0 installation and qualification

**Release hold.** Use this procedure only for an empty, isolated synthetic lab. The existing Phase G browser lab uses [port 35930](http://127.0.0.1:35930/). The stock Compose frontend below uses loopback port 3000. Never point test scripts at a live service. Older Vercel, Render and OCI examples describe separate topologies and cannot establish equivalent security.

## Prerequisites

- Choose a supported x86-64 Linux kernel with Landlock ABI 6 or newer, seccomp, cgroups v2, Unix peer credentials and working Docker init. Verify on the actual host. ARM64 remains unqualified. Begin **capacity testing** at 4 vCPUs, 16 GiB RAM and encrypted SSD capacity for the OS, images, PostgreSQL, private originals, index, two signature snapshots, temporary files and restore headroom. Size from the actual corpus, load and backup retention. Do not promise a free-tier fit.
- Use Docker Compose with support for `!override` and `!reset`. The runtime needs two verified immutable ClamAV database snapshots. Check the official signature source and engine compatibility offline before naming their private Docker volumes. Never substitute a synthetic scanner, set a custom timestamp or increase the 86,400-second age cap. Use a dedicated operator-owned directory for the scanner route. Ensure UID 12005 can read the route and cannot write it.
- Review the patch in a clean checkout first. Check LF with `git ls-files --eol scripts/qualification-clamd.conf scripts/qualification-bootstrap.sh`. Both working files must say `w/lf`. Confirm all PHP, JS and Python dependency audits for the **exact** candidate. The Python audit currently blocks promotion.
- Create a new private file outside Git, readable only by the operator. Follow the [credential contract](PHASE-F-QUALIFICATION.md#deployment-candidate-and-operating-procedure). Use separate random PostgreSQL bootstrap, migrator and application passwords, a new Laravel application key and a separate service token. For restoration recover the original encryption key from secure escrow. Do not expose values via shell history, Compose output, process arguments or screenshots. Use local generation and required screening, no provider credentials, no consent. Set the common `RELEASE_REVISION` at build and runtime. Set `OCR_LANGUAGES=ara+eng` to reproduce the scoped bilingual check. The 7/10 supplementary OCR finding is still open.

## Start a new lab

In Bash from the repository root set the private file path, unused project name and approved revision. Clear conflicting exported variables first. Keep private env files and route files separate. Stop at the first unsuccessful command. Do not reuse the identifiers of any existing installation.

```sh
set -eu
PRIVATE_ENV=/absolute/private/qualification.env
PROJECT=knowledge-v1-empty-lab
dc() {
  docker compose --env-file "$PRIVATE_ENV" -p "$PROJECT" -f compose.yaml -f compose.fpm.yaml \
    -f compose.qualification.yaml -f compose.scanners.yaml "$@"
}
test -z "$(docker volume ls -q --filter label=com.docker.compose.project=$PROJECT)"
test -z "$(docker ps -aq --filter label=com.docker.compose.project=$PROJECT)"
python scripts/check_fpm_contract.py
dc config --quiet
dc --profile provision build
dc up -d --wait database
dc run --no-deps --rm -T bootstrap
dc run --no-deps --rm -T migrate
dc run --no-deps --rm -T grants
dc up -d --wait scan-blue scan-green scan-gate
```

Bootstrap runs exactly once against a new database. Before continuing, follow the [scanner promotion procedure](PHASE-F-QUALIFICATION.md#corrective-review-27-december-2026) including both direct qualification runs, anti-downgrade check, atomic route selection and gateway qualification. Use the local AI image ID from `docker compose` or the reviewed build manifest. For the blue slot set `SCAN_NETWORK=${PROJECT}_blue` and `CANDIDATE=scan-blue`. For the gateway use `${PROJECT}_scan` and `scan-gate`. Require the same fresh signed pair and successful clean and harmless EICAR checks each time. A green health indicator alone does not qualify the route.

```sh
dc up -d --wait api worker scheduler frontend
python scripts/check_parser_isolation.py --project "$PROJECT"
dc exec -T php php artisan documents:audit-index --no-interaction
curl --fail --silent http://127.0.0.1:3000/api/readiness
python scripts/check_release.py --url http://127.0.0.1:3000 --revision "$(git rev-parse HEAD)"
```

Use the exact clean approved commit as the revision in that last example. A matching revision string cannot attest to a dirty build. Compare image digests and the independent patch manifest. No public ports beyond an approved ingress. Preserve the private FastCGI socket and verify network denials again. The isolated test harness used a separate loopback frontend and a local HTTPS API transport fixture. A public HTTPS chain through the frontend requires its own qualification.

## Stop, recovery and promotion

Use `dc stop` to keep volumes. Never use volume deletion for a restart or restore. Resume a valid existing installation with the same project and secrets, verify migrations and grants, requalify a current scanner slot and repeat the startup checks. Stop admitting uploads when the selected route expires or a slot changes. Follow the [runbook](OPERATIONS-RUNBOOK.md) for rollback and [Phase G acceptance record](PHASE-G-ACCEPTANCE.md) for remaining gates. These commands are an operator guide. The lab results cover the explicitly recorded variants only.
