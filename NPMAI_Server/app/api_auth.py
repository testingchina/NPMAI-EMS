"""
Authentication for the user-facing API (chat console + notification tokens).

How it works: the website (website/app.py) signs a short-lived token when a
user logs in - POST /api/api-token - containing that user's id and building.
Clients send it as  Authorization: Bearer <token>.  This module checks the
signature with the SAME secret (SECRET_KEY, shared with the website) and
hands the endpoints the user and building from the TOKEN. Endpoints never
trust a building_id or user_id sent in the request body, so one building
can never read another's data or register for its alerts.
"""
from dataclasses import dataclass
from typing import Optional

from fastapi import Header, HTTPException, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import settings

TOKEN_SALT = "npmai-api-token"  # must match website/app.py


@dataclass(frozen=True)
class ApiUser:
    user_id: str
    building_id: str


def make_token(secret: str, user_id, building_id: str) -> str:
    """Used by tests; the website has its own copy of this two-line logic."""
    return URLSafeTimedSerializer(secret, salt=TOKEN_SALT).dumps({"user_id": user_id, "building_id": building_id})


async def get_current_user(authorization: Optional[str] = Header(default=None)) -> ApiUser:
    if not settings.secret_key:
        # Fail closed: without a shared secret nothing can be verified.
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "API authentication is not configured (SECRET_KEY is empty)")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    token = authorization[7:].strip()
    try:
        data = URLSafeTimedSerializer(settings.secret_key, salt=TOKEN_SALT).loads(
            token, max_age=settings.api_token_max_age_seconds
        )
        return ApiUser(user_id=str(data["user_id"]), building_id=str(data["building_id"]))
    except SignatureExpired:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token expired - log in again")
    except (BadSignature, KeyError, TypeError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token")
