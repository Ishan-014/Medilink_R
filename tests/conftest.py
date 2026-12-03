"""Tests use a private PostgreSQL (pgserver) and the real MCP server processes."""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ["AI_API_KEY"] = ""                 # tests never call a real AI model
os.environ["MEDILINK_JWT_SECRET"] = "test-secret-that-is-long-enough-for-hs256"
os.environ["MEDILINK_DEMO_LOGIN"] = "1"

from scripts.dev import start_private_db, use_private_db

start_private_db()
use_private_db("medilink_test")

from backend.db import connect
from backend.mcp.gateway import GATEWAY
from scripts import init_db


@pytest.fixture(autouse=True)
def fresh_data():
    """Every test starts from the same demo data."""
    with connect() as conn, conn.cursor() as cursor:
        cursor.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    init_db.create_tables()
    init_db.create_view()
    init_db.add_demo()


@pytest.fixture(scope="session", autouse=True)
def gateway():
    GATEWAY.start()
    yield GATEWAY
    GATEWAY.stop()


@pytest.fixture(scope="session")
def api():
    from fastapi.testclient import TestClient

    from backend.main import app
    return TestClient(app)


@pytest.fixture
def login(api):
    def sign_in(role: str) -> dict:
        email, password = {"doctor": ("doctor@medilink.demo", "doctor123"),
                           "receptionist": ("reception@medilink.demo", "reception123")}[role]
        r = api.post("/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}
    return sign_in


DOCTOR = {"email": "doctor@medilink.demo", "role": "doctor"}
RECEPTION = {"email": "reception@medilink.demo", "role": "receptionist"}
