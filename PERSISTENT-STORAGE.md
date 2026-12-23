# Persistent document storage and indexes

## Storage layout

Laravel stores the original in a private S3-compatible bucket and records the storage disk per document. Existing rows with a null disk still point to the private local filesystem. SQLite and local uploads remain the development defaults. An authorized download streams a SHA-256-checked copy through Laravel. The application serves no public object URLs and sends no object ACL header.

FastAPI uses a separate PostgreSQL schema when `AI_INDEX_DSN` is set. pgvector stores provider embeddings at their existing dimensions. The query first selects chunks by authorized workspace, document, and embedding model using a composite index. The application retains its existing exact cosine, keyword and hybrid ranking. Approximate nearest-neighbor search is outside this change. Benchmark query egress and CPU before expanding the qualified corpus size.

The runtime pool opens up to four PostgreSQL connections per process. Transaction-scoped locks serialize lease acquisition, publication and deletion for the same document. Generation checks, leases and tombstones prevent obsolete work from republishing an index. Only completed transactions make chunks visible. PostgreSQL failure returns an explicit index-unavailable result and leaves the old SQLite index untouched.

## Cost and account requirements

- R2 Standard includes 10 GB-month of storage, one million Class A and ten million Class B requests each month, with free direct egress. An R2 subscription requires checkout. Usage above the allowance can be billed. Standard rates are US$0.015 per GB-month, US$4.50 per million Class A requests, and US$0.36 per million Class B requests as of December 13, 2026. Cloudflare has announced a storage rate increase to US$0.0185 for new subscriptions starting January 1, 2027. Infrequent Access has separate rates and no Standard free allowance. [R2 setup](https://developers.cloudflare.com/r2/get-started/) · [R2 pricing](https://developers.cloudflare.com/r2/pricing/) · [Rate change](https://developers.cloudflare.com/changelog/post/2026-12-08-r2-pricing-update/)
- Neon Free lists 1 GB Postgres storage, 100 CU-hours and 5 GB egress per project. Laravel rows, vector data and indexes share the existing project's quota. Frequent readiness probes and writes affect compute usage. The Free plan can suspend compute or reject growth when limits are reached. Provider-mode indexing and semantic queries still use the OpenAI embedding API. [Neon pricing](https://neon.com/pricing)

## Prepare the approved environment

1. Back up the relational database, FastAPI's SQLite index, and the recoverable private uploads from the running services before a restart. Pause uploads, indexing workers, and deletion for the final copy.
2. In Cloudflare, create a Standard R2 bucket with public access disabled. Create an Object Read & Write credential scoped to that bucket. Configure the same values on Laravel web and queue workers.

   | Variable | Value |
   |---|---|
   | `DOCUMENT_STORAGE_DISK` | `s3` |
   | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Bucket-scoped secret values |
   | `AWS_DEFAULT_REGION` | `auto` |
   | `AWS_BUCKET` | Private bucket name |
   | `AWS_ENDPOINT` | `https://<account-id>.r2.cloudflarestorage.com` |
   | `AWS_USE_PATH_STYLE_ENDPOINT` | `true` |

3. Configure `psql` for the selected database with an authorized schema owner, direct Neon endpoint, TLS verification, and a protected password source. Run `psql -v ON_ERROR_STOP=1 -f ai-service/index_schema.sql`. Create a login role dedicated to FastAPI using your secret-management procedure. Grant only database connection, schema usage and data operations on the index tables. Keep schema ownership and Laravel table privileges separate.

   ```sql
   GRANT USAGE ON SCHEMA knowledge_index TO knowledge_index_runtime;
   GRANT SELECT, INSERT, UPDATE, DELETE
     ON knowledge_index.chunks, knowledge_index.deleted_documents,
        knowledge_index.indexed_documents, knowledge_index.index_generations,
        knowledge_index.index_leases, knowledge_index.provider_daily_reservations
     TO knowledge_index_runtime;
   GRANT SELECT, INSERT ON knowledge_index.screening_revocations TO knowledge_index_runtime;
   ```

   Configure `AI_INDEX_DSN` on FastAPI only. Use the direct host, `sslmode=verify-full`, and a trusted root certificate. The pool configures session settings, so use a direct connection endpoint. Keep the provider and embedding configuration as-is. [Neon pgvector](https://neon.com/docs/extensions/pgvector) · [R2 S3 compatibility](https://developers.cloudflare.com/r2/api/s3/api/)

4. With the old FastAPI writers stopped, import the saved SQLite snapshot into an empty initialized target through `python ai-service/import_sqlite_index.py <saved-knowledge.sqlite>`. Set `AI_INDEX_DSN` for this process through a protected environment. The import preserves chunks, generation counters, deletion tombstones and screening revocations, including earlier inline detections. It discards prior clean receipts. Re-screen approved originals before reopening access. Run the import with a maintenance role authorized to lock the empty target, not by expanding the runtime role. Outstanding leases and a nonempty destination abort the import. If the SQLite file is gone, recover originals first and use authorized reindexing.
5. Apply Laravel migrations with `php artisan migrate --force`. The additive migration records the disk on new documents. Run `php artisan documents:copy-storage` on the instance or isolated restore that can read the old local files. Run with `--apply` to copy and verify SHA-256 hashes before updating references. Repeat with `--after=<last-id>` for subsequent batches. Retain and restrict the source backup. For files that are already gone, upload the identical file through **Re-upload original**. The API checks ownership and the recorded hash before repairing the same document ID. If no recorded hash exists, recover from a trusted backup or handle the file as an authorized new upload.
6. Roll out FastAPI with the PostgreSQL DSN, then Laravel web and workers with private storage settings, then Vercel for the recovery UI. Verify readiness, run `php artisan documents:audit-index` in bounded pages, and smoke-test authorized upload, preview, citation, spreadsheet analysis and recovery with synthetic fixtures before resuming writes.

## Rollback

Retain both copies and the pre-cutover database backup. `DOCUMENT_STORAGE_DISK=local` changes the destination for future uploads. Existing records continue reading their recorded disk, so keep a Laravel release that understands both disks. A release from before the storage adapter cannot read new S3-only originals. Do not discard S3 or roll back the storage column while any rows reference S3. For FastAPI, preserve PostgreSQL and use a verified, up-to-date SQLite snapshot before clearing `AI_INDEX_DSN`. A pre-cutover SQLite snapshot cannot serve documents indexed after cutover without reindexing. Compare both stores before switching traffic.
