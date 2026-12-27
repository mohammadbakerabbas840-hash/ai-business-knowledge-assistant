"""Validate the resolved FPM overlay with synthetic settings, without starting services."""
import json
import os
from pathlib import Path
import subprocess


def verify(qualified: bool):
    root = Path(__file__).resolve().parents[1]
    scope = {
        "AI_PROVIDER_QUALIFICATION_ONLY": "true",
        "AI_PROVIDER_QUALIFICATION_ORG_ID": "synthetic-org",
        "AI_PROVIDER_QUALIFICATION_OPERATOR_ID": "81",
        "AI_PROVIDER_QUALIFICATION_DOCUMENT_ID": "91",
        "AI_PROVIDER_QUALIFICATION_DOCUMENT_SHA256": "a" * 64,
        "AI_PROVIDER_QUALIFICATION_MODELS": "synthetic-model",
    }
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {"PATH", "SYSTEMROOT", "USERPROFILE", "HOME", "APPDATA", "PROGRAMFILES",
                              "LOCALAPPDATA", "TEMP", "TMP", "PROGRAMDATA", "WINDIR", "COMSPEC"}}
    env.update(scope, APP_KEY="test-app", AI_SERVICE_TOKEN="test-internal", POSTGRES_PASSWORD="test-db",
               AI_MODE="local", DOCUMENT_SCREENING_MODE="required", REQUIRE_MALWARE_SCAN="true")
    overlays = []
    if qualified:
        overlays = ["-f", "compose.qualification.yaml", "-f", "compose.scanners.yaml"]
        env.update(RUNTIME_PASSWORD="test-runtime", MIGRATION_PASSWORD="test-owner",
                   BLUE_SIGNATURE_VOLUME="test-blue", GREEN_SIGNATURE_VOLUME="test-green",
                   SCAN_ROUTE_DIR="./test-route")
    output = subprocess.check_output(
        ["docker", "compose", "--env-file", os.devnull, "-f", "compose.yaml", "-f", "compose.fpm.yaml",
         *overlays, "config", "--format", "json"], env=env, cwd=root)
    services = json.loads(output)["services"]
    for name in ("php", "ai", "worker", "scheduler"):
        config = services[name]["environment"]
        missing = [key for key, value in scope.items() if config.get(key) != value]
        if missing:
            raise SystemExit(f"{name} qualification mismatch: " + ", ".join(missing))
        if config.get("AI_MODE") != "local" or config.get("DOCUMENT_SCREENING_MODE") != "required":
            raise SystemExit(f"{name} screening or mode mismatch")
        if config.get("AI_SERVICE_TOKEN") != ("" if name == "scheduler" else "test-internal"):
            raise SystemExit(f"{name} service credential mismatch")
    for name in ("api", "parser", "frontend"):
        if any(key in services[name].get("environment", {}) for key in ("AI_SERVICE_TOKEN", "APP_KEY", "DB_PASSWORD")):
            raise SystemExit(f"{name} has unexpected application credentials")
    if qualified:
        for name in ("php", "worker", "scheduler"):
            config = services[name]["environment"]
            if (config.get("DB_USERNAME"), config.get("DB_PASSWORD")) != ("knowledge_runtime", "test-runtime"):
                raise SystemExit(f"{name} must use the restricted application role")
        for name in ("ai", "scan-gate", "scan-blue", "scan-green", "parser", "api", "frontend"):
            if any(key in services[name].get("environment", {}) for key in
                   ("POSTGRES_PASSWORD", "MIGRATION_PASSWORD", "DB_PASSWORD", "APP_KEY")):
                raise SystemExit(f"{name} has unexpected Laravel or database credentials")
        expected = {"ai": {"processing", "scan"}, "database": {"sql"}, "scheduler": {"sql"},
                    "php": {"sql", "processing"}, "worker": {"sql", "processing"}, "api": {"web"},
                    "scan-gate": {"scan", "blue", "green"}, "scan-blue": {"blue"}, "scan-green": {"green"}}
        for name, networks in expected.items():
            if set(services[name].get("networks", {})) != networks or services[name].get("ports"):
                raise SystemExit(f"{name} network boundary mismatch")
    print("Strict overlay" if qualified else "FPM", "qualification and credential contracts match.")


if __name__ == "__main__":
    verify(False)
    verify(True)
