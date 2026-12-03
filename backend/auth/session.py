"""Who is signed in, and what their role allows."""

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .credentials import JWT_ALGORITHM, JWT_SECRET

security = HTTPBearer()


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    try:
        payload = jwt.decode(credentials.credentials, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return {
            "user_id": payload["user_id"],
            "employee_id": payload.get("employee_id", payload["user_id"]),
            "email": payload["email"],
            "role": payload["role"],
            "auth_level": payload.get("auth_level", 1),
        }
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except (jwt.InvalidTokenError, KeyError):     # KeyError: a half-finished login token
        raise HTTPException(status_code=401, detail="Invalid token")


def doctor_only(current_user: dict = Depends(get_current_user)) -> dict:
    if current_user["role"] != "doctor":
        raise HTTPException(status_code=403, detail="Doctor access required")
    return current_user


def receptionist_only(current_user: dict = Depends(get_current_user)) -> dict:
    if current_user["role"] != "receptionist":
        raise HTTPException(status_code=403, detail="Receptionist access required")
    return current_user
