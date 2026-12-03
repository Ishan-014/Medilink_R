"""Doctor appointment slots."""

from typing import Any

from backend.db import connect, fetch_all, fetch_one

LOCAL = "to_char(start_at AT TIME ZONE INTERVAL '5 hours 30 minutes', 'Dy DD Mon, HH24:MI')"


def find_slots(department: str | None = None, limit: int = 5) -> list[dict[str, Any]]:
    return fetch_all(
        f"SELECT id AS slot_id, doctor, department, start_at::text, {LOCAL} AS when_local FROM appointment_slots "
        "WHERE patient_id IS NULL AND start_at > now() AND (%(d)s::text IS NULL OR department ILIKE %(d)s::text) "
        "ORDER BY start_at, id LIMIT %(n)s", {"d": department or None, "n": max(1, min(int(limit), 20))})


def list_patient_appointments(patient_id: str) -> list[dict[str, Any]]:
    return fetch_all(
        f"SELECT id AS slot_id, doctor, department, start_at::text, {LOCAL} AS when_local, reason FROM appointment_slots "
        "WHERE patient_id = %s AND start_at > now() ORDER BY start_at", (patient_id,))


def get_slot(slot_id: int) -> dict[str, Any] | None:
    return fetch_one(
        f"SELECT id AS slot_id, doctor, department, start_at::text, {LOCAL} AS when_local, patient_id, "
        "start_at > now() AS in_future FROM appointment_slots WHERE id = %s", (slot_id,))


def book_appointment(patient_id: str, slot_id: int, reason: str, booked_by: str) -> dict[str, Any]:
    with connect() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT 1 FROM patients WHERE id = %s", (patient_id,))
        if not cursor.fetchone():
            raise ValueError(f"Patient {patient_id} was not found.")
        cursor.execute(          # one statement, so two people cannot take the same slot
            "UPDATE appointment_slots SET patient_id = %s, reason = %s, booked_by = %s "
            "WHERE id = %s AND patient_id IS NULL AND start_at > now() RETURNING start_at", (patient_id, reason, booked_by, slot_id))
        row = cursor.fetchone()
        if not row:
            raise ValueError("That slot is no longer free.")
        cursor.execute("SAVEPOINT keep")      # an older database may not have these columns
        try:
            cursor.execute("UPDATE patients SET next_appointment = %s, appointment_status = 'Scheduled' WHERE id = %s",
                           (row[0].isoformat(), patient_id))
        except Exception:
            cursor.execute("ROLLBACK TO SAVEPOINT keep")
    return get_slot(slot_id)
