"""Create local environment files and a shared service credential; preserve API keys."""
from pathlib import Path
import secrets
import shutil

root = Path(__file__).resolve().parent.parent
backend = root / "backend" / ".env"
ai = root / "ai-service" / ".env"
for target in (backend, ai):
    if not target.exists():
        shutil.copyfile(target.with_name(".env.example"), target)

existing = next((line.split("=", 1)[1] for line in backend.read_text().splitlines()
                 if line.startswith("AI_SERVICE_TOKEN=") and line.split("=", 1)[1]), None)
token = existing or secrets.token_hex(32)


def set_value(path, key, value):
    lines = [line for line in path.read_text(encoding="utf-8-sig").splitlines()
             if not line.startswith(key + "=")]
    path.write_text("\n".join([*lines, f"{key}={value}", ""]), encoding="utf-8")


set_value(backend, "AI_SERVICE_TOKEN", token)
set_value(ai, "AI_SERVICE_TOKEN", token)
if not any(line.startswith("AI_MODE=") for line in ai.read_text(encoding="utf-8").splitlines()):
    provider_configured = any(line.startswith("OPENAI_API_KEY=") and line.split("=", 1)[1].strip()
                              for line in ai.read_text(encoding="utf-8").splitlines())
    set_value(ai, "AI_MODE", "provider" if provider_configured else "local")
set_value(backend, "AI_SERVICE_URL", "http://127.0.0.1:8001")
set_value(backend, "DB_QUEUE_RETRY_AFTER", "360")
(root / "backend" / "database" / "database.sqlite").touch(exist_ok=True)
print("Local service credentials configured. See README.md for optional AI provider settings.")
