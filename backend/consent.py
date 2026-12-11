"""The patient's own say over AI: may AI agents read their record?

The patient sets this in the app. When it is off, care team reviews (started by a doctor
or by the Ward Sentinel), the AI chat and the Scribe refuse to read that patient's record.
Doctors and receptionists still open the record on their own screens, and ward alerts
still work, because those are people and fixed rules, not AI.
"""

from backend.db import audit, fetch_one

MESSAGE = "This patient has turned off AI access to their record in the MediLink app."


class NoConsent(PermissionError):
    def __init__(self) -> None:
        super().__init__(MESSAGE)


def allows_ai(patient_id: str | None) -> bool:
    if not patient_id:
        return True
    row = fetch_one("SELECT ai_access FROM patient_preferences WHERE patient_id = %s", (patient_id.strip().upper(),))
    return row is None or row["ai_access"]


def require_ai(patient_id: str | None) -> None:
    if not allows_ai(patient_id):
        raise NoConsent()


def set_ai_access(patient_id: str, allowed: bool) -> dict:
    row = fetch_one(
        "INSERT INTO patient_preferences (patient_id, ai_access) VALUES (%s, %s) "
        "ON CONFLICT (patient_id) DO UPDATE SET ai_access = EXCLUDED.ai_access, changed_at = now() "
        "RETURNING ai_access, changed_at", (patient_id, allowed))
    audit(f"patient:{patient_id}", "patient", "consent.ai_on" if allowed else "consent.ai_off", patient_id)
    return row


def preferences(patient_id: str) -> dict:
    row = fetch_one("SELECT ai_access, changed_at FROM patient_preferences WHERE patient_id = %s", (patient_id,))
    return row or {"ai_access": True, "changed_at": None}
