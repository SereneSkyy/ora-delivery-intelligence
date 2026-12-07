"""Passwords and tokens.

- Passwords are stored only as Argon2id hashes (slow on purpose, with a random salt).
- Access tokens are short-lived signed JWTs (15 minutes by default).
- Refresh tokens are random strings; only their SHA-256 hash is stored in the database.
"""

import hashlib
import secrets
import uuid
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings
from app.core.timeutils import utcnow

_hasher = PasswordHasher()  # Argon2id with safe default settings
JWT_ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


# Used when the e-mail is unknown, so the response takes about as long as a real check.
_DUMMY_HASH = _hasher.hash("this-is-not-a-real-password")


def burn_password_check(password: str) -> None:
    verify_password(password, _DUMMY_HASH)


def create_access_token(user_id: uuid.UUID, role: str) -> tuple[str, int]:
    """Return (token, lifetime in seconds)."""
    settings = get_settings()
    now = utcnow()
    payload = {
        "sub": str(user_id),
        "role": role,
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, settings.secret_key, algorithm=JWT_ALGORITHM)
    return token, settings.access_token_minutes * 60


def decode_access_token(token: str) -> dict | None:
    """Return the token contents, or None if it is invalid, expired or the wrong kind."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.PyJWTError:
        return None
    if payload.get("type") != "access":
        return None
    return payload


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def new_refresh_token() -> tuple[str, str]:
    """Return (the token to give the browser, the hash to store in the database)."""
    raw = secrets.token_urlsafe(48)
    return raw, hash_token(raw)
