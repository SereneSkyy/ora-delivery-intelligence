from app.db import models

from .conftest import GOOD_PASSWORD


def login(client, email="pm@example.com", password=GOOD_PASSWORD):
    return client.post("/auth/login", json={"email": email, "password": password})


def test_login_success_returns_token_and_cookie(client, make_user):
    make_user()
    response = login(client)
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == "pm@example.com"
    assert "refresh_token" in response.cookies
    assert "httponly" in response.headers["set-cookie"].lower()


def test_wrong_password_and_unknown_user_give_the_same_message(client, make_user):
    make_user()
    wrong = login(client, password="not-the-password")
    unknown = login(client, email="nobody@example.com")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_account_locks_after_five_failures(client, make_user):
    make_user()
    for _ in range(5):
        assert login(client, password="bad-password").status_code == 401
    # Even the correct password is refused while the account is locked.
    assert login(client).status_code == 429


def test_me_requires_a_valid_token(client, make_user):
    make_user()
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
    token = login(client).json()["access_token"]
    ok = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200
    assert ok.json()["email"] == "pm@example.com"


def test_only_admin_can_use_admin_route(client, make_user):
    make_user(email="pm@example.com", role="project_manager")
    make_user(email="admin@example.com", role="admin")

    pm_token = login(client, email="pm@example.com").json()["access_token"]
    denied = client.get("/admin/ping", headers={"Authorization": f"Bearer {pm_token}"})
    assert denied.status_code == 403

    admin_token = login(client, email="admin@example.com").json()["access_token"]
    allowed = client.get("/admin/ping", headers={"Authorization": f"Bearer {admin_token}"})
    assert allowed.status_code == 200


def test_refresh_rotates_and_reuse_is_detected(client, make_user, db_session):
    make_user()
    login(client)
    old_cookie = client.cookies.get("refresh_token")

    first = client.post("/auth/refresh")
    assert first.status_code == 200
    new_cookie = client.cookies.get("refresh_token")
    assert new_cookie != old_cookie  # a new refresh token was issued

    # Using the OLD token again is treated as theft: it fails and ends all sessions.
    reuse = client.post("/auth/refresh", headers={"Cookie": f"refresh_token={old_cookie}"})
    assert reuse.status_code == 401
    still_active = (
        db_session.query(models.RefreshToken)
        .filter(models.RefreshToken.revoked_at.is_(None))
        .count()
    )
    assert still_active == 0


def test_logout_revokes_the_refresh_token(client, make_user):
    make_user()
    login(client)
    assert client.post("/auth/logout").status_code == 200
    assert client.post("/auth/refresh").status_code == 401


def test_login_events_are_written_to_the_audit_log(client, make_user, db_session):
    make_user()
    login(client, password="bad-password")
    login(client)
    actions = [row.action for row in db_session.query(models.AuditLog).all()]
    assert "login_failed" in actions
    assert "login_success" in actions


def test_security_headers_are_present(client):
    response = client.get("/health")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
