from dotenv import load_dotenv
load_dotenv()

from fastapi import (
    FastAPI,
    HTTPException,
    Depends,
    UploadFile,
    File
)

from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from pydantic import BaseModel, Field

from typing import Optional, List
from datetime import datetime, timedelta, timezone
from contextlib import asynccontextmanager

import jwt
import os

from pwdlib import PasswordHash

from backend.auth.router import router as auth_router
from backend.auth.credentials import JWT_SECRET, JWT_ALGORITHM
from backend.auth.session import doctor_only, get_current_user, receptionist_only
from backend.agents.chat import run_conversation
from backend.consent import NoConsent
from backend.control import Stopped
from backend.db import connect
from backend.mcp.gateway import GATEWAY
from backend.routers.care import interrupt_old_runs, router as care_router
from backend.agents import sentinel
from backend.routers.phase2 import router as phase2_router
from backend.routers.patient import router as patient_router
from backend.routers.ivr import router as ivr_router
from backend.services import access_service, document_service
from backend.services.patient_service import administrative_view

# ==========================================================
# FASTAPI APPLICATION
# ==========================================================

@asynccontextmanager
async def lifespan(_app):
    GATEWAY.start()          # starts the MCP servers
    interrupt_old_runs()     # a restart ends reviews that were still running
    sentinel.start()
    yield
    sentinel.stop()
    GATEWAY.stop()


app = FastAPI(
    title="MediLink Backend",
    version="2.0",
    lifespan=lifespan
)

# Three-layer staff authentication: credentials → ID card → face.
app.include_router(auth_router)
app.include_router(care_router)
app.include_router(phase2_router)
app.include_router(patient_router)      # the patient app (mobile/)
app.include_router(ivr_router)          # the phone line (Twilio)


@app.exception_handler(Stopped)
def agents_are_stopped(_request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(NoConsent)
def patient_said_no(_request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=403)


# ==========================================================
# CORS
# React frontend access
# ==========================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8081",        # the patient app, run in a browser (npx expo start --web)
        "http://127.0.0.1:8081",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==========================================================
# PASSWORD HASHING
# ==========================================================

password_hash = PasswordHash.recommended()


# ==========================================================
# JWT CONFIGURATION
# ==========================================================

SECRET_KEY = JWT_SECRET

ALGORITHM = "HS256"

TOKEN_EXPIRE_MINUTES = 60



MAX_FILE_SIZE = 5 * 1024 * 1024


def query(sql, params=()):
    """Run a query and return (column names, rows)."""
    with connect() as conn, conn.cursor() as cursor:
        cursor.execute(sql, params)
        return [d[0] for d in cursor.description], cursor.fetchall()


def normalize_patient_record(patient):
    if not patient:
        return None

    normalized = dict(patient)

    if "patient_id" not in normalized and "id" in normalized:
        normalized["patient_id"] = normalized["id"]
    if "id" not in normalized and "patient_id" in normalized:
        normalized["id"] = normalized["patient_id"]

    if "first_name" not in normalized or "last_name" not in normalized:
        raw_name = str(normalized.get("name") or normalized.get("first_name") or "").strip()
        if raw_name:
            parts = raw_name.split()
            normalized["first_name"] = parts[0] if parts else ""
            normalized["last_name"] = " ".join(parts[1:]) if len(parts) > 1 else ""
        else:
            normalized["first_name"] = normalized.get("first_name") or ""
            normalized["last_name"] = normalized.get("last_name") or ""

    if "department" not in normalized:
        normalized["department"] = normalized.get("department") or "Clinical"

    return normalized


# ==========================================================
# REQUEST MODELS
# ==========================================================

class LoginRequest(BaseModel):

    email: str
    password: str


class ChatRequest(BaseModel):

    message: str = Field(max_length=20000)
    history: List[dict] = []
    patient_id: Optional[str] = Field(default=None, max_length=40)      # the patient on the screen


# ==========================================================
# JWT TOKEN CREATION
# ==========================================================

def create_access_token(
    user_id,
    email,
    role
):

    expiry = (
        datetime.now(timezone.utc)
        + timedelta(
            minutes=TOKEN_EXPIRE_MINUTES
        )
    )

    payload = {

        "user_id": user_id,

        "email": email,

        "role": role,

        "exp": expiry
    }

    return jwt.encode(
        payload,
        SECRET_KEY,
        algorithm=ALGORITHM
    )


# ==========================================================
# HOME
# ==========================================================

@app.get("/")
def home():

    return {
        "message":
            "MediLink backend is running"
    }


# ==========================================================
# LOGIN (password only)
#
# The real login has three steps (backend/auth/router.py). This
# shortcut skips the ID card and the face check, so it works only
# when MEDILINK_DEMO_LOGIN=1 is set on the server.
# ==========================================================

def demo_login_allowed():
    return os.getenv("MEDILINK_DEMO_LOGIN") == "1"


@app.get("/login/options")
def login_options():
    return {"demo_login": demo_login_allowed()}


@app.post("/login")
def login(data: LoginRequest):
    if not demo_login_allowed():
        raise HTTPException(status_code=403, detail="Password-only login is turned off.")

    _, rows = query(
        "SELECT user_id, full_name, email, password_hash, role, is_active FROM users WHERE email = %s",
        (data.email.strip(),),
    )
    if not rows or not password_hash.verify(data.password, rows[0][3]):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    user_id, full_name, email, _, role, is_active = rows[0]
    if not is_active:
        raise HTTPException(status_code=403, detail="User account disabled")

    return {
        "message": "Login successful",
        "access_token": create_access_token(str(user_id), email, role),
        "token_type": "bearer",
        "user": {"user_id": str(user_id), "full_name": full_name, "email": email, "role": role},
    }


# ==========================================================
# CURRENT USER
# ==========================================================

@app.get("/me")
def get_me(current_user=Depends(get_current_user)):
    _, rows = query("SELECT full_name FROM users WHERE user_id::text = %s", (current_user["user_id"],))
    return current_user | {"full_name": rows[0][0] if rows else current_user["email"]}


# ==========================================================
# PATIENTS
# ==========================================================

def patient_rows(sql, params=()):
    columns, rows = query(sql, params)
    return [normalize_patient_record(dict(zip(columns, row))) for row in rows]


@app.get("/doctor/patients")
def doctor_patients(q: Optional[str] = None, current_user=Depends(doctor_only)):
    search = f"%{(q or '').strip()}%"
    patients = patient_rows(
        """
        SELECT * FROM patients
        WHERE id ILIKE %s OR name ILIKE %s OR phone ILIKE %s OR email ILIKE %s OR conditions ILIKE %s
        ORDER BY id LIMIT 100
        """,
        (search,) * 5,
    )
    return {"logged_in_as": current_user["role"], "patients": patients}


@app.get("/receptionist/patients")
def receptionist_patients(q: Optional[str] = None, current_user=Depends(receptionist_only)):
    search = f"%{(q or '').strip()}%"
    patients = patient_rows(
        """
        SELECT * FROM receptionist_patient_view
        WHERE patient_id ILIKE %s OR first_name ILIKE %s OR last_name ILIKE %s
           OR COALESCE(assigned_doctor, '') ILIKE %s OR COALESCE(department, '') ILIKE %s
        ORDER BY patient_id LIMIT 100
        """,
        (search,) * 5,
    )
    return {"logged_in_as": current_user["role"], "patients": patients}


def one_patient(patient_id):
    found = patient_rows("SELECT * FROM patients WHERE id = %s LIMIT 1", (patient_id,))
    if not found:
        raise HTTPException(status_code=404, detail="Patient not found")
    return found[0]


@app.get("/doctor/patient/{patient_id}")
def doctor_patient_detail(patient_id: str, current_user=Depends(doctor_only)):
    patient = one_patient(patient_id)
    access_service.record_view(current_user, patient["id"], "record")      # the patient sees this in their app
    return patient


@app.get("/receptionist/patient/{patient_id}")
def receptionist_patient_detail(patient_id: str, current_user=Depends(receptionist_only)):
    # Receptionists get administrative fields only, never clinical ones.
    patient = one_patient(patient_id)
    access_service.record_view(current_user, patient["id"], "record")
    return normalize_patient_record(administrative_view(patient))


# ==========================================================
# ROLE-AWARE CHATBOT
# EHR + uploaded document support
# ==========================================================

@app.post("/chat")
def chatbot(
    data: ChatRequest,
    current_user=Depends(get_current_user)
):
    message = (data.message or "").strip()

    if not message:
        raise HTTPException(
            status_code=400,
            detail="Message cannot be empty",
        )

    if current_user["role"] not in {"doctor", "receptionist"}:
        raise HTTPException(
            status_code=403,
            detail="Unsupported role",
        )

    try:
        return run_conversation(message, history=data.history, user=current_user, patient_id=data.patient_id)
    except HTTPException:
        raise
    except Exception as exc:
        import logging
        logging.exception("Chat agent failed")
        raise HTTPException(
            status_code=500,
            detail="Unable to process the request right now. Please try again later.",
        ) from exc


# ==========================================================
# DOCUMENT UPLOAD
# PDF + TXT
# ==========================================================

@app.post("/chat/upload")
async def upload_chat_document(file: UploadFile = File(...), current_user=Depends(get_current_user)):
    filename = os.path.basename((file.filename or "uploaded_file").replace("\\", "/"))
    if not filename.lower().endswith((".pdf", ".txt")):
        raise HTTPException(status_code=400, detail="Only PDF and TXT files are currently supported.")

    contents = await file.read(MAX_FILE_SIZE + 1)
    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="File is too large. Maximum size is 5 MB.")

    try:
        pages = await run_in_threadpool(document_service.read_pages, filename, contents)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await run_in_threadpool(document_service.save, current_user["user_id"], filename, pages)

    text = "\n".join(pages)
    return {
        "message": "Document uploaded and processed successfully.",
        "filename": filename,
        "file_type": "PDF" if filename.lower().endswith(".pdf") else "TXT",
        "pages": len(pages),
        "characters_extracted": len(text),
        "preview": text[:500],
    }
