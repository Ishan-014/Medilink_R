"""One-time sign-in codes for the patient app.

A code is 6 digits, lasts 5 minutes, works once, and allows 5 tries. Only a keyed hash is
stored, so reading the database does not reveal a code.
"""

import hashlib
import hmac
import secrets

from backend.db import execute, fetch_one

from .credentials import JWT_SECRET

CODE_MINUTES = 5
CODE_TRIES = 5


def _hash(patient_id: str, code: str) -> str:
    return hmac.new(JWT_SECRET.encode(), f"{patient_id}:{code}".encode(), hashlib.sha256).hexdigest()


def seconds_since_last(patient_id: str) -> float | None:
    row = fetch_one("SELECT extract(epoch FROM now() - created_at) AS s FROM patient_login_codes WHERE patient_id = %s",
                    (patient_id,))
    return float(row["s"]) if row else None


def new_code(patient_id: str) -> str:
    """A fresh code. It replaces any earlier one and resets the tries."""
    code = f"{secrets.randbelow(10 ** 6):06d}"
    execute("INSERT INTO patient_login_codes (patient_id, code_hash, expires_at) "
            "VALUES (%s, %s, now() + make_interval(mins => %s)) ON CONFLICT (patient_id) DO UPDATE SET "
            "code_hash = EXCLUDED.code_hash, attempts = 0, expires_at = EXCLUDED.expires_at, created_at = now()",
            (patient_id, _hash(patient_id, code), CODE_MINUTES))
    return code


def check(patient_id: str, code: str) -> bool:
    """True once for the right code. Every try counts, right or wrong, before the code is compared."""
    # One statement, so two guesses at once cannot both get a free try.
    row = fetch_one("UPDATE patient_login_codes SET attempts = attempts + 1 WHERE patient_id = %s "
                    "AND expires_at > now() AND attempts < %s RETURNING code_hash", (patient_id, CODE_TRIES))
    if not row or not hmac.compare_digest(row["code_hash"], _hash(patient_id, code)):
        return False
    # Used once: if two people send the right code at the same moment, only one delete succeeds.
    return execute("DELETE FROM patient_login_codes WHERE patient_id = %s AND code_hash = %s",
                   (patient_id, row["code_hash"])) == 1


def forget(patient_id: str) -> None:
    execute("DELETE FROM patient_login_codes WHERE patient_id = %s", (patient_id,))
