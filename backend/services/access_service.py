"""Who looked at a patient's record, and what was done with it: the patient's side of the audit trail.

Opening a record is written to the audit trail like every other action. The patient app reads
the audit trail for that one patient and turns each entry into a plain sentence. Staff are
shown by name and role, never by e-mail address.
"""

from typing import Any

from backend.db import audit, fetch_all, fetch_one

REPEAT_MINUTES = 10      # the same person opening the same record again soon is one visit, not many


def record_view(user: dict, patient_id: str | None, how: str) -> None:
    """Note that a person on the staff read this patient's record. how: record, chat or mcp."""
    if not patient_id:
        return
    patient_id = patient_id.strip().upper()
    action = f"record.{how}"
    recent = fetch_one(
        "SELECT 1 FROM audit_log WHERE actor = %s AND action = %s AND patient_id = %s "
        "AND created_at > now() - make_interval(mins => %s) LIMIT 1",
        (user["email"], action, patient_id, REPEAT_MINUTES))
    if not recent and fetch_one("SELECT 1 FROM patients WHERE id = %s", (patient_id,)):
        audit(user["email"], user["role"], action, patient_id)


def _names() -> dict[str, str]:
    return {r["email"]: r["full_name"] for r in fetch_all("SELECT email, full_name FROM users")}


ROLE_NAMES = {"doctor": "Doctor", "receptionist": "Receptionist"}


def _who(row: dict, names: dict[str, str]) -> tuple[str, str]:
    """(display name, kind). kind is you, staff, ai or system."""
    actor, role = row["actor"], row["role"]
    if actor.startswith("patient:") or role == "patient":
        return "You", "you"
    if role in ROLE_NAMES:
        name = names.get(actor)
        return (f"{name} ({ROLE_NAMES[role]})" if name else f"A {ROLE_NAMES[role].lower()}"), "staff"
    if role == "agent":
        return actor, "ai"
    return "MediLink", "system"


def _sentence(row: dict, who: str, kind: str) -> tuple[str, str]:
    """(title, more). Anything unknown is still shown, by its action name."""
    action, d = row["action"], row["detail"] or {}
    title = d.get("title") or ""
    if kind == "you" and action == "proposal.pending":         # a request from the app waits like any proposal
        return f"You asked for: {title}", "A person at reception will confirm it."
    if kind == "you" and action == "proposal.blocked":
        return f"Your request could not be made: {title}", "The slot was taken or is in the past."
    texts: dict[str, tuple[str, str]] = {
        "record.record": (f"{who} opened your record", "From the staff app."),
        "record.chat": (f"{who} asked the AI assistant about you", "The assistant read your record to answer."),
        "record.mcp": (f"{who} looked up your record with a test tool", "MCP Explorer, used by doctors."),
        "mcp.try": (f"{who} looked up your record with a test tool", "MCP Explorer, used by doctors."),
        "review.started": (f"{who} started an AI care team review", d.get("goal", "")),
        "proposal.pending": (f"An AI agent proposed a change: {title}", "Nothing changes unless a person approves it."),
        "proposal.blocked": (f"The safety rules blocked an AI proposal: {title}", "Nothing was changed."),
        "proposal.approved": (f"{who} approved: {title}", d.get("note") or ""),
        "proposal.rejected": (f"{who} rejected: {title}", d.get("note") or ""),
        "proposal.stale": (f"A proposal was out of date and not used: {title}", "Your record had changed since."),
        "proposal.failed": (f"An approved change could not be made: {title}", "Nothing was changed."),
        "alert.raised": (f"Ward Sentinel raised an alert (score {d.get('score')})", "Your vital signs crossed a warning level."),
        "alert.acknowledged": (f"{who} responded to your ward alert", ""),
        "alert.resolved": ("Your ward alert was resolved", "Your vital signs came back to a safe level."),
        "ward.simulated": (f"{who} played demo bedside readings", "Demo mode only."),
        "invoice.created": (f"{who} created a bill of Rs {d.get('amount_inr')}", ""),
        "invoice.void": (f"{who} cancelled a bill", ""),
        "payment.paid": ("A bill was paid", ""),
        "payment.failed": ("A payment did not go through", "No money was taken."),
        "consent.ai_on": ("You allowed AI agents to read your record", ""),
        "consent.ai_off": ("You turned off AI access to your record", "AI reviews, AI chat and the Scribe will refuse."),
        "patient.signed_in": ("You signed in to the MediLink app", ""),
        "patient.phone_call": ("You called the MediLink phone line",
                               "A test call from the staff app." if d.get("simulated") else
                               "A demo call from another number." if d.get("demo") else "Recognised by the number you called from."),
        "phone.failed": ("Someone called the phone line and could not confirm your date of birth",
                         "If this was not you, please tell the reception desk."),
    }
    return texts.get(action, (f"{who}: {action}", title))


def feed(patient_id: str, limit: int = 100, before: int | None = None) -> list[dict[str, Any]]:
    rows = fetch_all(
        "SELECT id, actor, role, action, detail, created_at FROM audit_log WHERE patient_id = %s "
        "AND (%s::bigint IS NULL OR id < %s::bigint) ORDER BY id DESC LIMIT %s",
        (patient_id, before, before, max(1, min(limit, 200))))
    names = _names()
    out = []
    for row in rows:
        who, kind = _who(row, names)
        title, more = _sentence(row, who, kind)
        out.append({"id": row["id"], "at": row["created_at"].isoformat(), "kind": kind, "who": who,
                    "action": row["action"], "title": title, "more": more})
    return out


def summary(patient_id: str, days: int = 30) -> dict[str, int]:
    """Counts for the app's home screen."""
    rows = fetch_all(
        "SELECT role, action FROM audit_log WHERE patient_id = %s AND created_at > now() - make_interval(days => %s)",
        (patient_id, days))
    return {
        "staff_views": sum(r["action"].startswith("record.") and r["role"] in ROLE_NAMES for r in rows),
        "ai_reviews": sum(r["action"] == "review.started" for r in rows),
        "ai_proposals": sum(r["action"] in ("proposal.pending", "proposal.blocked") for r in rows),
        "days": days,
    }
