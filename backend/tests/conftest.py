import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.ratelimit import login_limiter, refresh_limiter
from app.core.security import hash_password
from app.db import models
from app.db.base import Base
from app.db.session import get_db
from app.main import app

GOOD_PASSWORD = "Correct-Horse-Battery-9"


@pytest.fixture()
def db_session():
    """A throw-away in-memory database, created fresh for every test."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    login_limiter.reset()
    refresh_limiter.reset()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def make_user(db_session):
    def _make(email="pm@example.com", role="project_manager", password=GOOD_PASSWORD):
        user = models.User(
            email=email, full_name="Test User", role=role, password_hash=hash_password(password)
        )
        db_session.add(user)
        db_session.commit()
        return user

    return _make
