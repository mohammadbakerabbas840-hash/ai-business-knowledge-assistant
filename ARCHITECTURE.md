# System architecture

## Strict local candidate

The [installation guide](DEPLOYMENT.md) uses four Compose layers. The browser reaches the same-origin Next.js workspace. The local test also uses a separate loopback HTTPS path to exercise the API proxy. A single public ingress with the complete frontend path still requires target qualification.

- PostgreSQL belongs to an internal SQL network. Only one-shot provisioning uses bootstrap and migration credentials. PHP-FPM, worker and scheduler use a restricted runtime account. The scheduler enqueues bounded reconciliation and has no AI token.
- nginx reaches FPM through a private 0660 socket. PHP and the queue worker reach authenticated FastAPI on the processing network. FastAPI cannot directly access application SQL, FastCGI or originals. The application owns private bytes. A separate persistent index holds tenant-scoped evidence.
- The scan gateway reconstructs allowed operations and pins the selected immutable ClamAV slot. Only the operator changes its read-only route. Screening binds identity, version, digest, generation and freshness. Loss of eligibility blocks original access and evidence use. Reconciliation preserves revocation.
- FastAPI verifies the non-root parser on the same Unix connection before sending content. Protocol 3 requires landlock-seccomp-v1. The parser has no network or shared data volumes. A bounded scratch area, worker limits and process cleanup complement kernel policy. These controls do not guarantee containment of every compromised native library.
- Local selection uses no paid service. Both processing and scanner networks are internal. Provider qualification would require a separately approved, constrained egress design, fresh consent, reservations and identity checks.

The browser uses a same-origin API. Laravel decides which documents a caller may use. FastAPI receives the authorized identifiers, retrieves passages and validates citations before Laravel makes a completed answer available to the workspace.

```mermaid
flowchart LR
    Browser --> Edge[Caddy HTTPS ingress]
    Edge --> UI[Next.js]
    UI --> Gateway[Private nginx FastCGI]
    Gateway --> API[Laravel on PHP-FPM]
    API --> DB[(PostgreSQL)]
    API --> Uploads[(Private document storage)]
    Worker[Laravel queue worker] --> DB
    Worker --> Uploads
    Worker --> AI[Private FastAPI]
    API --> AI
    AI --> Index[(Persistent SQLite search index)]
    AI --> Parser[Network-isolated parser over Unix socket]
    AI --> Gate[Filtered scan gateway]
    Gate --> Slots[Private ClamAV slots]
    Scheduler --> DB
    AI -. separately approved only .-> Providers[External providers]
```

## Boundaries and data ownership

| Component | Owns |
| --- | --- |
| Next.js | Workspace UI, locale and streaming presentation |
| Laravel and Sanctum | Identity, membership and grants, document metadata, conversation persistence, queue state and auditing |
| FastAPI | Document ingestion coordination, retrieval, context assembly and provider calls |
| Parser | Bounded parsing and English or Arabic OCR |
| Storage | PostgreSQL and private uploads for application records. The FastAPI SQLite index stores workspace-scoped retrieval data. Native development can use SQLite for Laravel as well. |

Browser API calls use a Sanctum bearer token stored for the browser tab. Laravel checks identity, workspace membership and document access and rechecks applicable permissions before returning or persisting in-flight results. The FastAPI boundary has independent service-token authentication. Uploads, databases, the parser socket and the retrieval index stay behind the public ingress.

## Ingestion and retrieval

Laravel queues an upload for parsing and indexing. Ownership and generation fencing prevent stale work from publishing the wrong version. Indexing records completion before newly indexed content becomes eligible for retrieval. A newer document version becomes current after successful indexing and, where configured, publication approval.

Document quarantine is logical. Pending bytes remain in private storage. FastAPI scans the verified original before parsing, creating embeddings, or reusing cached chunks. Its authenticated indexing response supplies a clean receipt bound to the workspace, document ID, SHA-256, version, generation, scan time, and policy. Laravel validates the receipt and publishes it atomically with Ready. Content queries carry the screened digest, document version and generation so an independently restored index cannot substitute another result. The internal compatibility protocol binds both services to the same effective screening policy on each protected request. Original downloads verify bytes, the active source identity and index eligibility again. Clean receipts expire. A positive detection during ingestion or spreadsheet processing records a denial independently of the published index. Its key is workspace namespace, document ID, original digest and version. Generation is recorded for diagnosis but excluded from the key so retries cannot clear the denial. The same transaction cancels the matching lease. Claim and publication check that denial under the same document lock, and reads exclude revoked identities. Laravel independently quarantines matching originals and retries unacknowledged revocations. Saved artifacts retain original digest and version provenance. Legacy documents and imported indexes have no clean verdict. The explicit synthetic-only profile keeps unscanned results marked unverified and is rejected for Render or provider processing.

Local mode searches text and returns source-backed excerpts. Provider mode uses OpenAI embeddings with lexical and semantic ranking. Generation uses the configured OpenAI or Gemini model. Document text is treated as untrusted context. The verifier checks citation identifiers and verbatim evidence, and Laravel rechecks the document scope before persistence.

## Streaming and operations

The HTTPS path passes provisional claims and heartbeats. On the tested local chain, the private FastCGI gateway propagates client aborts to PHP and FastAPI closes the offline upstream connection. Laravel persists a verified final answer with an idempotent turn identifier. The exact behavior of live computation and billing requires provider evidence.

Back up PostgreSQL, private uploads and the retrieval index together at a coordinated checkpoint. Use the [operations runbook](OPERATIONS-RUNBOOK.md) for staging, restore and production qualification.
## Persistent storage option

Laravel can keep originals in a private S3-compatible bucket. Each document records its own storage disk. FastAPI can keep scoped chunks, embeddings, leases, generations and tombstones in PostgreSQL with pgvector. Local uploads and SQLite remain available for development. [Storage architecture and cutover guide](PERSISTENT-STORAGE.md)
