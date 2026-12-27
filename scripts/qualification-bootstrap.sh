#!/bin/sh
# One-time initialization of an empty, disposable PostgreSQL 17 application database.
# Run without a TTY. Never reset roles/passwords on existing installations.
set -eu
: "${PGPASSWORD:?}" "${MIGRATION_PASSWORD:?}" "${RUNTIME_PASSWORD:?}"
test ! -t 0
test "$PGDATABASE" = knowledge
test "$PGUSER" = knowledge
test "$PGPASSWORD" != "$MIGRATION_PASSWORD" && test "$MIGRATION_PASSWORD" != "$RUNTIME_PASSWORD" && test "$PGPASSWORD" != "$RUNTIME_PASSWORD" || exit 1
for password in "$MIGRATION_PASSWORD" "$RUNTIME_PASSWORD"; do
    case "$password" in *[!a-fA-F0-9]*) exit 1 ;; esac
    test "${#password}" -ge 48
done
# psql \password generates SCRAM verifiers client-side. No raw passwords in SQL or argv.
{
    cat <<'SQL'
BEGIN;
SET password_encryption = 'scram-sha-256';
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_class WHERE relnamespace = 'public'::regnamespace) THEN
        RAISE EXCEPTION 'Provision only a new empty database';
    END IF;
END $$;
CREATE ROLE knowledge_migrate LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE knowledge_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
REVOKE ALL ON DATABASE knowledge FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE knowledge TO knowledge_migrate, knowledge_runtime;
GRANT USAGE, CREATE ON SCHEMA public TO knowledge_migrate;
GRANT USAGE ON SCHEMA public TO knowledge_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE knowledge_migrate REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
\password knowledge_migrate
SQL
    printf '%s\n%s\n' "$MIGRATION_PASSWORD" "$MIGRATION_PASSWORD"
    printf '%s\n' '\password knowledge_runtime'
    printf '%s\n%s\n' "$RUNTIME_PASSWORD" "$RUNTIME_PASSWORD"
    printf '%s\n' 'COMMIT;'
} | psql -X -v ON_ERROR_STOP=1
