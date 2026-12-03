import hashlib
import hmac
import secrets
from datetime import timedelta

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select

from .config import settings
from .db import get_db
from .emailer import send_login_code
from .models import AuthSession, LoginCode, User, now

router = APIRouter(prefix="/v1/auth", tags=["auth"])
bearer = HTTPBearer()


class EmailIn(BaseModel):
    email: EmailStr


class VerifyIn(BaseModel):
    email: EmailStr
    code: str


def hash_code(email: str, code: str) -> str:
    return hashlib.sha256(f"{email}:{code}:{settings.code_pepper}".encode()).hexdigest()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@router.post("/request-code")
def request_code(body: EmailIn, db=Depends(get_db)):
    email = body.email.lower().strip()
    recent = db.scalar(
        select(func.count()).select_from(LoginCode)
        .where(LoginCode.email == email, LoginCode.created_at > now() - timedelta(hours=1))
    )
    if recent >= 5:
        raise HTTPException(429, "Too many codes requested. Try again in an hour.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.add(LoginCode(email=email, code_hash=hash_code(email, code), expires_at=now() + timedelta(minutes=10)))
    db.commit()
    try:
        send_login_code(email, code)
    except Exception:
        raise HTTPException(502, "We could not send the code. Please try again in a few minutes.")
    return {"ok": True}


@router.post("/verify-code")
def verify_code(body: VerifyIn, db=Depends(get_db)):
    email = body.email.lower().strip()
    lc = db.scalars(
        select(LoginCode)
        .where(LoginCode.email == email, LoginCode.used_at.is_(None), LoginCode.expires_at > now())
        .order_by(LoginCode.id.desc())
    ).first()
    if not lc or lc.attempts >= 5:
        raise HTTPException(400, "This code has expired. Please request a new one.")
    lc.attempts += 1
    if not hmac.compare_digest(lc.code_hash, hash_code(email, body.code.strip())):
        db.commit()
        raise HTTPException(400, "That code is not correct.")
    lc.used_at = now()

    user = db.scalar(select(User).where(User.email == email))
    if not user:  # first login = signup, and starts the free year
        user = User(email=email, premium_until=now() + timedelta(days=settings.free_year_days))
        db.add(user)
    db.commit()
    db.refresh(user)

    token = secrets.token_urlsafe(32)
    db.add(AuthSession(user_id=user.id, token_hash=hash_token(token)))
    db.commit()
    return {
        "token": token, "email": user.email, "display_name": user.display_name,
        "premium_until": user.premium_until,
    }


def current_user(cred: HTTPAuthorizationCredentials = Depends(bearer), db=Depends(get_db)) -> User:
    session = db.scalar(
        select(AuthSession).where(
            AuthSession.token_hash == hash_token(cred.credentials),
            AuthSession.revoked_at.is_(None),
        )
    )
    if session:
        user = db.get(User, session.user_id)
        if user:
            return user

    try:
        data = jwt.decode(cred.credentials, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Please log in again.")
    user = db.get(User, int(data["sub"]))
    if not user:
        raise HTTPException(401, "Please log in again.")
    return user


@router.post("/logout")
def logout(
    cred: HTTPAuthorizationCredentials = Depends(bearer),
    db=Depends(get_db),
    _user: User = Depends(current_user),
):
    session = db.scalar(
        select(AuthSession).where(
            AuthSession.token_hash == hash_token(cred.credentials),
            AuthSession.revoked_at.is_(None),
        )
    )
    if session:
        session.revoked_at = now()
        db.commit()
    return {"ok": True}
