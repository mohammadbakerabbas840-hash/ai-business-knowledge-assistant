# System architecture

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
    AI --> Providers[Configured provider APIs]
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

Local mode searches text and returns source-backed excerpts. Provider mode uses OpenAI embeddings with lexical and semantic ranking. Generation uses the configured OpenAI or Gemini model. Document text is treated as untrusted context. The verifier checks citation identifiers and verbatim evidence, and Laravel rechecks the document scope before persistence.

## Streaming and operations

The HTTPS path passes provisional claims and heartbeats. On the tested local chain, the private FastCGI gateway propagates client aborts to PHP and FastAPI closes the offline upstream connection. Laravel persists a verified final answer with an idempotent turn identifier. The exact behavior of live computation and billing requires provider evidence.

Back up PostgreSQL, private uploads and the retrieval index together at a coordinated checkpoint. Use the [operations runbook](OPERATIONS-RUNBOOK.md) for staging, restore and production qualification.
