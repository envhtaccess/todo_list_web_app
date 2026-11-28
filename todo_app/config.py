from __future__ import annotations

import ipaddress
import os
import secrets
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def load_dotenv(env_path: Path) -> dict[str, str]:
    """Parse a simple KEY=VALUE .env file without overwriting existing env vars."""
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
            val = val[1:-1]
        values[key] = val
    return values


def _resolve_jwt_secret(env_values: dict[str, str], db_path: Path) -> str:
    secret = os.environ.get("TODO_JWT_SECRET") or env_values.get("TODO_JWT_SECRET")
    if secret:
        return secret

    secret_file = db_path.parent / ".jwt_secret"
    if secret_file.is_file():
        existing = secret_file.read_text(encoding="utf-8").strip()
        if existing:
            return existing

    db_path.parent.mkdir(parents=True, exist_ok=True)
    generated = secrets.token_urlsafe(48)
    secret_file.write_text(generated, encoding="utf-8")
    try:
        os.chmod(secret_file, 0o600)
    except OSError:
        pass
    return generated


def _parse_bool(raw: str | None, default: bool = False) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _is_loopback_host(host: str) -> bool:
    normalized = host.strip("[]").lower()
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    db_path: Path
    jwt_secret: str
    jwt_ttl_seconds: int
    cookie_secure: bool
    static_dir: Path
    trust_proxy: bool = False


def load_settings(
    *,
    env_file: Path | None = None,
    host: str | None = None,
    port: int | None = None,
    db_path: str | Path | None = None,
) -> Settings:
    """Build runtime settings from CLI overrides, environment variables, and .env."""
    target_env = env_file or (BASE_DIR / ".env")
    env_values = load_dotenv(target_env)

    def get(name: str, fallback: str) -> str:
        return os.environ.get(name) or env_values.get(name) or fallback

    resolved_host = host or get("TODO_HOST", "127.0.0.1")
    resolved_port = port if port is not None else int(get("TODO_PORT", "8000"))
    if not (0 <= resolved_port <= 65535):
        raise ValueError("TODO_PORT должен быть в диапазоне 0..65535")

    raw_db = str(db_path) if db_path is not None else get("TODO_DB_PATH", str(BASE_DIR / "data" / "todo.db"))
    resolved_db = Path(raw_db)
    if not resolved_db.is_absolute():
        resolved_db = BASE_DIR / resolved_db

    jwt_secret = _resolve_jwt_secret(env_values, resolved_db)
    jwt_ttl = int(get("TODO_JWT_TTL", str(7 * 24 * 3600)))
    if jwt_ttl <= 0:
        raise ValueError("TODO_JWT_TTL должен быть положительным числом")
    cookie_secure_default = not _is_loopback_host(resolved_host)
    cookie_secure = _parse_bool(
        os.environ.get("TODO_COOKIE_SECURE") or env_values.get("TODO_COOKIE_SECURE"),
        cookie_secure_default,
    )
    trust_proxy = _parse_bool(os.environ.get("TODO_TRUST_PROXY") or env_values.get("TODO_TRUST_PROXY"), False)

    return Settings(
        host=resolved_host,
        port=resolved_port,
        db_path=resolved_db,
        jwt_secret=jwt_secret,
        jwt_ttl_seconds=jwt_ttl,
        cookie_secure=cookie_secure,
        static_dir=BASE_DIR,
        trust_proxy=trust_proxy,
    )
