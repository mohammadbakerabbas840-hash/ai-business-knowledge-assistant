"""Server-only provider settings with explicit credential source precedence."""
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import re
import stat
import tomllib
from urllib.parse import urlsplit

from dotenv import dotenv_values

SERVICE_DIR = Path(__file__).resolve().parent
OPENAI_ENDPOINT = "https://api.openai.com/v1"
GEMINI_PREFIX = "gemini/"
LOCAL_MODEL = "local-excerpts"
KEY_NAMES = ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")
_OPENAI_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:+/-]{0,99}")
_GEMINI_MODEL = re.compile(r"gemini-[a-z0-9][a-z0-9.-]{0,84}")


class ConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class ProviderSettings:
    mode: str
    openai_key: str = field(repr=False)
    gemini_key: str = field(repr=False)
    openai_url: str
    embedding_model: str
    openai_models: tuple[str, ...]
    gemini_models: tuple[str, ...]
    generation_provider: str

    @property
    def generation_models(self) -> tuple[str, ...]:
        if self.generation_provider == "gemini":
            return self.gemini_models + self.openai_models
        return self.openai_models + self.gemini_models

    def contains_key(self, value: str) -> bool:
        return any(key and key in value for key in (self.openai_key, self.gemini_key))

    @property
    def embedding_signature(self) -> str:
        if self.mode == "local":
            return LOCAL_MODEL
        if self.openai_url == OPENAI_ENDPOINT:
            return self.embedding_model
        return self.embedding_model + "@" + hashlib.sha256(self.openai_url.encode()).hexdigest()[:16]


def private_toml(path: Path) -> dict:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return {}
    except OSError:
        raise ConfigurationError("Cannot inspect AI service secrets.toml.") from None
    if (not stat.S_ISREG(metadata.st_mode) or
        getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or
        (os.name != "nt" and (metadata.st_mode & 0o077 or metadata.st_uid != os.geteuid()))):
        raise ConfigurationError("AI service secrets.toml must be a private regular file owned by the service user.")
    try:
        with path.open("rb") as stream:
            contents = stream.read(16_385)
        if len(contents) > 16_384:
            raise ConfigurationError("AI service secrets.toml exceeds its size limit.")
        return tomllib.loads(contents.decode("utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        raise ConfigurationError("AI service secrets.toml cannot be read as TOML.") from None


def _credential(environment, dotenv, private, provider, *names) -> str:
    table = private.get(provider, {})
    if not isinstance(table, dict) or not isinstance(table.get("api_key", ""), str):
        raise ConfigurationError("AI service secrets.toml requires string API keys in the provider tables.")
    values = [*(environment.get(name) for name in names), table.get("api_key"), *(dotenv.get(name) for name in names)]
    key = next((value.strip() for value in values if value and value.strip()), "")
    if key and (len(key) > 4096 or any(not 33 <= ord(char) <= 126 for char in key)):
        raise ConfigurationError("AI provider credentials must be printable values without whitespace.")
    return key


def load_provider_settings(
    environment: Mapping[str, str], dotenv: Mapping[str, str | None], secret_path: Path,
) -> ProviderSettings:
    private = private_toml(secret_path)

    def setting(name: str, default: str = "") -> str:
        return (environment.get(name) or dotenv.get(name) or default).strip()

    openai_key = _credential(environment, dotenv, private, "openai", "OPENAI_API_KEY")
    gemini_key = _credential(environment, dotenv, private, "gemini", "GEMINI_API_KEY", "GOOGLE_API_KEY")
    mode = setting("AI_MODE", "local")
    default_provider = setting("AI_GENERATION_PROVIDER", "openai")
    if mode not in {"local", "provider"} or default_provider not in {"openai", "gemini"}:
        raise ConfigurationError("AI_MODE or AI_GENERATION_PROVIDER is invalid.")
    if mode == "provider" and not openai_key:
        raise ConfigurationError("Configure OPENAI_API_KEY for provider-mode embeddings.")
    if mode == "provider" and default_provider == "gemini" and not gemini_key:
        raise ConfigurationError("Configure GEMINI_API_KEY or GOOGLE_API_KEY for the default generation provider.")

    base = setting("OPENAI_BASE_URL", OPENAI_ENDPOINT).rstrip("/")
    try:
        url = urlsplit(base)
        port = url.port
        valid_url = (url.scheme == "https" or (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}))
        valid_url = valid_url and bool(url.hostname) and not (url.username or url.password or url.query or url.fragment)
        valid_url = valid_url and (port is None or port > 0) and not any(c.isspace() for c in base)
    except ValueError:
        valid_url = False
    if not valid_url:
        raise ConfigurationError("OPENAI_BASE_URL must be HTTPS or loopback HTTP, with no credentials, query or fragment.")

    def models(default: str, extra: str, pattern: re.Pattern) -> tuple[str, ...]:
        names = tuple(dict.fromkeys([default, *(item.strip() for item in extra.split(",") if item.strip())]))
        if len(names) > 20 or any(not pattern.fullmatch(name) for name in names):
            raise ConfigurationError("An AI model setting contains invalid model names.")
        return names

    openai = models(setting("OPENAI_MODEL", "gpt-4.1-mini"), setting("OPENAI_MODELS"), _OPENAI_MODEL)
    gemini = models(setting("GEMINI_MODEL", "gemini-3.1-flash-lite"), setting("GEMINI_MODELS"), _GEMINI_MODEL)
    embedding = setting("EMBEDDING_MODEL", "text-embedding-3-small")
    settings = ProviderSettings(mode, openai_key, gemini_key, base, embedding, openai,
                                tuple(GEMINI_PREFIX + name for name in gemini) if gemini_key else (), default_provider)
    if (not _OPENAI_MODEL.fullmatch(embedding) or any(name.startswith((GEMINI_PREFIX, "local-")) for name in openai)
        or any(settings.contains_key(value) for value in (*openai, *gemini, embedding, base))):
        raise ConfigurationError("An AI model or endpoint setting is invalid.")
    return settings


LOCAL_ENV = dotenv_values(SERVICE_DIR / ".env", encoding="utf-8-sig")
for name, value in LOCAL_ENV.items():
    if name not in KEY_NAMES and value is not None:
        os.environ.setdefault(name, value)


@lru_cache(maxsize=1)
def provider_settings() -> ProviderSettings:
    return load_provider_settings(os.environ, LOCAL_ENV, SERVICE_DIR / "secrets.toml")
