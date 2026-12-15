BEGIN;
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
CREATE SCHEMA IF NOT EXISTS knowledge_index;
SET LOCAL search_path TO knowledge_index, public;

CREATE TABLE IF NOT EXISTS chunks (
    owner text NOT NULL, document text NOT NULL, position integer NOT NULL,
    source text NOT NULL, content text NOT NULL, vector public.vector, model text NOT NULL,
    PRIMARY KEY (owner, document, position)
);
CREATE INDEX IF NOT EXISTS chunks_scope_model ON chunks (owner, document, model, position);
CREATE TABLE IF NOT EXISTS deleted_documents (owner text, document text, PRIMARY KEY (owner, document));
CREATE TABLE IF NOT EXISTS indexed_documents (
    owner text, document text, digest text NOT NULL, signature text NOT NULL, chunks integer NOT NULL,
    PRIMARY KEY (owner, document)
);
CREATE TABLE IF NOT EXISTS index_generations (
    owner text, document text, generation bigint NOT NULL, PRIMARY KEY (owner, document)
);
CREATE TABLE IF NOT EXISTS index_leases (
    owner text, document text, generation bigint NOT NULL, token text NOT NULL,
    expires_at bigint NOT NULL, PRIMARY KEY (owner, document)
);
CREATE TABLE IF NOT EXISTS provider_daily_reservations (
    owner text NOT NULL, day text NOT NULL, reserved bigint NOT NULL CHECK (reserved >= 0),
    PRIMARY KEY (owner, day)
);
COMMIT;
