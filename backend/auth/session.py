"""Who is signed in, and what their role allows.

Staff (doctor, receptionist) and patients sign in differently and use different screens.
get_current_user is for staff only: a patient's app login is refused there, so no staff
endpoint can be reached from the patient app, even one that only asks "is anyone signed in?".
"""

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .credentials import JWT_ALGORITHM, JWT_SECRET

security = HTTPBearer()
STAFF_ROLES = {"doctor", "receptionist"}


def _decode(credentials: HTTPAuthorizationCredentials) -> dict:
    try:
        return jwt.decode(credentials.credentials, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    payload = _decode(credentials)
    try:
        user = {
            "user_id": payload["user_id"],
            "employee_id": payload.get("employee_id", payload["user_id"]),
            "email": payload["email"],
            "role": payload["role"],
            "auth_level": payload.get("auth_level", 1),
        }
    except KeyError:      # a half-finished login token
        raise HTTPException(status_code=401, detail="Invalid token")
    if user["role"] not in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff sign-in required")
    return user


def doctor_only(current_user: dict = Depends(get_current_user)) -> dict:
    if current_user["role"] != "doctor":
        raise HTTPException(status_code=403, detail="Doctor access required")
    return current_user


def receptionist_only(current_user: dict = Depends(get_current_user)) -> dict:
    if current_user["role"] != "receptionist":
        raise HTTPException(status_code=403, detail="Receptionist access required")
    return current_user


def patient_only(credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    """A patient signed in to the app. The patient ID comes from the signed token, never from the request."""
    payload = _decode(credentials)
    if payload.get("role") != "patient" or not payload.get("patient_id"):
        raise HTTPException(status_code=403, detail="Patient sign-in required")
    return {"patient_id": payload["patient_id"], "role": "patient", "actor": f"patient:{payload['patient_id']}"}
