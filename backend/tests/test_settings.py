import pytest
from pydantic import ValidationError

from app.core.config import Settings

REAL = {
    "secret_key": "a" * 40,
    "pseudonym_key": "b" * 40,
    "app_db_password": "c" * 24,
}


def make(**overrides):
    # _env_file=None: ignore any .env on the machine running the tests.
    return Settings(_env_file=None, **{**REAL, **overrides})


def test_real_secrets_are_accepted_in_production():
    assert make(app_env="production").is_production


@pytest.mark.parametrize("field", ["secret_key", "pseudonym_key", "app_db_password"])
def test_production_refuses_the_sample_values_from_env_example(field):
    with pytest.raises(ValidationError, match="production"):
        make(app_env="production", **{field: "replace-with-a-random-secret-of-at-least-32-bytes"})


def test_development_allows_sample_values():
    assert not make(
        app_env="development", app_db_password="replace-with-a-third-random-secret"
    ).is_production


def test_short_keys_are_refused_everywhere():
    with pytest.raises(ValidationError, match="32 bytes"):
        make(secret_key="too-short")
