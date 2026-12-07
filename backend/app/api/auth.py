"""Login, token refresh, logout and 'who am I'."""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.ratelimit import client_ip, limit_login, limit_refresh
from app.core.security import (
    burn_password_check,
    create_access_token,
    hash_password,
    hash_token,
    new_refresh_token,
    password_needs_rehash,
    verify_password,
)
from app.core.timeutils import as_utc, utcnow
from app.db.models import RefreshToken, User
from app.db.session import get_db
from app.schemas.auth import LoginRequest, TokenResponse, UserOut
from app.services.audit import write_audit

router = APIRouter(prefix="/auth", tags=["auth"])
settings = get_settings()

REFRESH_COOKIE = "refresh_token"
GENERIC_LOGIN_ERROR = "Invalid email or password."


def _set_refresh_cookie(request: Request, response: Response, raw_token: str) -> None:
    # HttpOnly: JavaScript cannot read it. SameSite=Strict: other sites cannot trigger it.
    # Path=/auth: the browser only sends it to the auth routes.
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=raw_token,
        max_age=settings.refresh_token_days * 24 * 3600,
        httponly=True,
        secure=settings.is_production or request.url.scheme == "https",
        samesite="strict",
        path="/auth",
    )


def _issue_tokens(db: Session, user: User, request: Request, response: Response) -> TokenResponse:
    access_token, expires_in = create_access_token(user.id, user.role)
    raw_refresh, refresh_hash = new_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=refresh_hash,
            expires_at=utcnow() + timedelta(days=settings.refresh_token_days),
        )
    )
    _set_refresh_cookie(request, response, raw_refresh)
    return TokenResponse(
        access_token=access_token, expires_in=expires_in, user=UserOut.model_validate(user)
    )


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(limit_login)])
def login(
    body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)
) -> TokenResponse:
    ip = client_ip(request)
    now = utcnow()
    email = body.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))

    if user is None or not user.is_active:
        # Same message and similar timing as a wrong password, so nobody can discover
        # which e-mail addresses have accounts.
        burn_password_check(body.password)
        write_audit(db, action="login_failed", ip=ip, details={"reason": "unknown_or_inactive"})
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, GENERIC_LOGIN_ERROR)

    if user.locked_until is not None and as_utc(user.locked_until) > now:
        write_audit(db, action="login_blocked_locked", user_id=user.id, ip=ip)
        db.commit()
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many failed attempts. Please wait and try again later.",
        )

    if not verify_password(body.password, user.password_hash):
        user.failed_login_count = (user.failed_login_count or 0) + 1
        details = {"reason": "wrong_password", "failed_count": user.failed_login_count}
        if user.failed_login_count >= settings.max_failed_logins:
            user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
            user.failed_login_count = 0
            details["locked"] = True
        write_audit(db, action="login_failed", user_id=user.id, ip=ip, details=details)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, GENERIC_LOGIN_ERROR)

    # Success
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    token_response = _issue_tokens(db, user, request, response)
    write_audit(db, action="login_success", user_id=user.id, ip=ip)
    db.commit()
    return token_response


@router.post("/refresh", response_model=TokenResponse, dependencies=[Depends(limit_refresh)])
def refresh(request: Request, response: Response, db: Session = Depends(get_db)) -> TokenResponse:
    """Swap a valid refresh token for a new access token and a NEW refresh token (rotation)."""
    ip = client_ip(request)
    now = utcnow()
    raw = request.cookies.get(REFRESH_COOKIE)
    invalid = HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired. Please sign in again.")
    if not raw:
        raise invalid

    token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw)))
    if token is None:
        raise invalid

    if token.revoked_at is not None:
        # An old token was used again. That may mean it was stolen, so end every session.
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == token.user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        write_audit(db, action="refresh_reuse_detected", user_id=token.user_id, ip=ip)
        db.commit()
        response.delete_cookie(REFRESH_COOKIE, path="/auth")
        raise invalid

    user = db.get(User, token.user_id)
    if as_utc(token.expires_at) <= now or user is None or not user.is_active:
        raise invalid

    token.revoked_at = now
    token_response = _issue_tokens(db, user, request, response)
    write_audit(db, action="token_refreshed", user_id=user.id, ip=ip)
    db.commit()
    return token_response


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> dict[str, str]:
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw:
        token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw)))
        if token is not None and token.revoked_at is None:
            token.revoked_at = utcnow()
            write_audit(db, action="logout", user_id=token.user_id, ip=client_ip(request))
            db.commit()
    response.delete_cookie(REFRESH_COOKIE, path="/auth")
    return {"detail": "Signed out."}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user
