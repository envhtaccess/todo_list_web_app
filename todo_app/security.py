from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Any


class JWTError(ValueError):
    """Raised when a JWT token is malformed, invalid, or expired."""


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    try:
        return base64.urlsafe_b64decode(segment + padding)
    except Exception as exc:
        raise JWTError("Invalid base64url encoding") from exc


def hash_password(password: str) -> str:
    """Hash a password using scrypt with a random 16-byte salt."""
    salt = secrets.token_bytes(16)
    n, r, p = 2**14, 8, 1
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=32,
    )
    return f"scrypt${n}${r}${p}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored scrypt hash."""
    try:
        algo, n_str, r_str, p_str, salt_hex, hash_hex = stored_hash.split("$")
        if algo != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_str),
            r=int(r_str),
            p=int(p_str),
            dklen=len(expected),
        )
        return hmac.compare_digest(derived, expected)
    except Exception:
        return False


def encode_jwt(
    *,
    user_id: int,
    username: str,
    secret: str,
    ttl_seconds: int = 7 * 24 * 3600,
    now: int | None = None,
) -> str:
    """Create a signed HS256 JWT session token."""
    issued_at = int(time.time()) if now is None else int(now)
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": str(user_id),
        "username": username,
        "iat": issued_at,
        "exp": issued_at + int(ttl_seconds),
        "jti": secrets.token_hex(12),
    }

    header_seg = _b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    payload_seg = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = f"{header_seg}.{payload_seg}".encode("ascii")
    signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_seg}.{payload_seg}.{_b64url_encode(signature)}"


def decode_jwt(token: str, secret: str, *, now: int | None = None) -> dict[str, Any]:
    """Validate an HS256 JWT token and return its claims."""
    if not token or not isinstance(token, str):
        raise JWTError("Missing token")

    parts = token.split(".")
    if len(parts) != 3:
        raise JWTError("Malformed token")

    header_seg, payload_seg, sig_seg = parts
    try:
        header = json.loads(_b64url_decode(header_seg).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_seg).decode("utf-8"))
    except JWTError:
        raise
    except Exception as exc:
        raise JWTError("Malformed JSON in token") from exc

    if not isinstance(header, dict) or header.get("alg") != "HS256" or header.get("typ") != "JWT":
        raise JWTError("Unsupported JWT header")

    signing_input = f"{header_seg}.{payload_seg}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    actual_sig = _b64url_decode(sig_seg)
    if not hmac.compare_digest(actual_sig, expected_sig):
        raise JWTError("Invalid token signature")

    if not isinstance(payload, dict):
        raise JWTError("Invalid payload")

    exp = payload.get("exp")
    current_time = int(time.time()) if now is None else int(now)
    if (
        isinstance(exp, bool)
        or not isinstance(exp, (int, float))
        or not math.isfinite(exp)
        or current_time >= exp
    ):
        raise JWTError("Token expired")

    iat = payload.get("iat")
    if iat is not None and (isinstance(iat, bool) or not isinstance(iat, (int, float)) or not math.isfinite(iat)):
        raise JWTError("Invalid issued-at claim")

    jti = payload.get("jti")
    if not isinstance(jti, str) or not jti.strip():
        raise JWTError("Invalid token identifier")

    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.isdigit():
        raise JWTError("Invalid subject claim")

    return payload


class AuthRateLimiter:
    """Thread-safe sliding-window rate limiter for authentication endpoints."""

    def __init__(self, max_attempts: int = 20, window_seconds: int = 60) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, *, now: float | None = None) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds) for a client key."""
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_seconds

        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_attempts:
                retry_after = max(1, math.ceil(bucket[0] + self.window_seconds - current))
                return False, retry_after

            bucket.append(current)
            return True, 0
