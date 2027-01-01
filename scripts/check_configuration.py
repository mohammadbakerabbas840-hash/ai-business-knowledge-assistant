"""Validate a candidate configuration locally without contacting services or printing values."""
import argparse
from hmac import compare_digest
import os
from pathlib import Path, PurePosixPath
import sys
from urllib.parse import urlsplit

from dotenv import dotenv_values
from psycopg.conninfo import conninfo_to_dict
from psycopg import ProgrammingError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai-service"))
from provider_config import ConfigurationError, load_provider_settings


def valid_origin(value):
    try:
        url = urlsplit(value)
        return (url.scheme in {"http", "https"} and bool(url.hostname) and url.path in {"", "/"}
                and not any(symbol in value for symbol in ("@", "?", "#", "\\"))
                and not any(char.isspace() for char in value) and (url.port is None or url.port > 0))
    except ValueError:
        return False


def check(ai, laravel, frontend, *, secrets, hosted=False, indexed_with=None):
    errors = []
    try:
        settings = load_provider_settings(ai, {}, secrets)
    except ConfigurationError:
        settings = None
        errors.append("FastAPI provider configuration is invalid. Check the AI mode, credentials, endpoint and model allowlist.")
    ai_token = ai.get("AI_SERVICE_TOKEN", "")
    backend_token = laravel.get("AI_SERVICE_TOKEN", "")
    if not ai_token or not compare_digest(ai_token.encode(), backend_token.encode()):
        errors.append("FastAPI and Laravel require matching, nonempty AI_SERVICE_TOKEN values.")
    for name, config in (("AI_SERVICE_URL", laravel), ("LARAVEL_URL", frontend)):
        if not valid_origin(config.get(name, "")):
            errors.append(f"{name} must identify an explicit HTTP or HTTPS origin.")
    if hosted:
        if not PurePosixPath(ai.get("PARSER_SOCKET") or "").is_absolute():
            errors.append("Hosted FastAPI requires an absolute private PARSER_SOCKET path.")
        if any(config.get("DOCUMENT_SCREENING_MODE", "required") != "required" for config in (ai, laravel)):
            errors.append("Hosted FastAPI and Laravel require strict document screening.")
    disk = laravel.get("DOCUMENT_STORAGE_DISK", "local")
    if disk not in {"local", "s3"}:
        errors.append("DOCUMENT_STORAGE_DISK must be local or s3.")
    if disk == "s3" and any(not laravel.get(name) for name in ("AWS_BUCKET", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_DEFAULT_REGION")):
        errors.append("The S3 disk requires a bucket, region and both credentials.")
    endpoint = laravel.get("AWS_ENDPOINT", "")
    if disk == "s3" and endpoint and (not valid_origin(endpoint) or (hosted and not endpoint.startswith("https://"))):
        errors.append("AWS_ENDPOINT must be an origin and must use HTTPS for hosted staging.")
    if hosted and laravel.get("APP_DEBUG", "").lower() not in {"false", "0"}:
        errors.append("Hosted staging requires APP_DEBUG=false.")
    if dsn := ai.get("AI_INDEX_DSN"):
        try:
            connection = conninfo_to_dict(dsn)
            if hosted and connection.get("sslmode") != "verify-full":
                errors.append("Hosted AI_INDEX_DSN requires sslmode=verify-full.")
        except (ProgrammingError, ValueError):
            errors.append("AI_INDEX_DSN is not a valid PostgreSQL connection string.")
    if indexed_with and settings and indexed_with != settings.embedding_signature:
        errors.append("Index embedding signature differs from this configuration. Verify or reindex staging originals.")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for service in ("ai", "laravel", "frontend"):
        parser.add_argument(f"--{service}-env", type=Path,
                            help="Environment file for the service. Omit to use the process environment.")
    parser.add_argument("--ai-secrets", type=Path, default=Path(__file__).with_name("no-provider-secrets.toml"))
    parser.add_argument("--hosted", action="store_true")
    parser.add_argument("--indexed-with", help="Embedding signature from a trusted index inventory")
    args = parser.parse_args()

    def read(path):
        if path is None:
            return os.environ
        if not path.is_file():
            parser.error("A requested environment file is missing.")
        return {key: value for key, value in dotenv_values(path, encoding="utf-8-sig").items() if value is not None}

    errors = check(read(args.ai_env), read(args.laravel_env), read(args.frontend_env),
                   secrets=args.ai_secrets, hosted=args.hosted, indexed_with=args.indexed_with)
    for error in errors:
        print(error, file=sys.stderr)
    if not errors:
        print("Configuration contract passed. Runtime qualification is a separate gate.")
    return bool(errors)


if __name__ == "__main__":
    raise SystemExit(main())
