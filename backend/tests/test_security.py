import time
import uuid
from datetime import timedelta

import jwt
import pytest
from fastapi import HTTPException

from app.core.config import get_settings
from app.core.ratelimit import RateLimiter
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    hash_token,
    new_refresh_token,
    verify_password,
)
from app.core.timeutils import utcnow


def test_password_hash_is_salted_and_verifiable():
    first = hash_password("Another-Strong-Pass-1")
    second = hash_password("Another-Strong-Pass-1")
    assert first != second  # random salt, so the same password gives different hashes
    assert verify_password("Another-Strong-Pass-1", first)
    assert not verify_password("wrong-password", first)


def test_access_token_round_trip():
    token, seconds = create_access_token(user_id=uuid.uuid4(), role="admin")
    payload = decode_access_token(token)
    assert payload is not None
    assert payload["role"] == "admin"
    assert seconds == get_settings().access_token_minutes * 60


def test_tampered_token_is_rejected():
    token, _ = create_access_token(user_id=uuid.uuid4(), role="admin")
    assert decode_access_token(token + "x") is None


def test_expired_token_is_rejected():
    settings = get_settings()
    now = utcnow()
    expired = jwt.encode(
        {
            "sub": "123",
            "type": "access",
            "iat": now - timedelta(hours=2),
            "exp": now - timedelta(hours=1),
        },
        settings.secret_key,
        algorithm="HS256",
    )
    assert decode_access_token(expired) is None


def test_refresh_token_hash_matches():
    raw, stored = new_refresh_token()
    assert stored == hash_token(raw)
    assert raw != stored


def test_rate_limiter_blocks_after_limit():
    limiter = RateLimiter(max_calls=3, window_seconds=60)
    for _ in range(3):
        limiter.check("1.2.3.4")
    with pytest.raises(HTTPException) as error:
        limiter.check("1.2.3.4")
    assert error.value.status_code == 429
    limiter.check("5.6.7.8")  # a different address is not affected


def test_rate_limiter_window_expires():
    limiter = RateLimiter(max_calls=1, window_seconds=0)
    limiter.check("a")
    time.sleep(0.01)
    limiter.check("a")  # the old hit has expired, so this is allowed
