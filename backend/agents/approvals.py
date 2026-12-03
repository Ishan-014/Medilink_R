"""Proposed changes: the safety gate, the person's decision, and carrying it out.

This is the only code that may run a tool that changes data.
"""

from typing import Any

from backend import control
from backend.db import Json, audit, execute, fetch_all, fetch_one
from backend.mcp.gateway import GATEWAY
from backend.services.billing_service import to_paise
from backend.services.safety_service import split_list

FIELDS = {"update_patient_medications": "medications", "update_patient_allergies": "allergies",
          "update_patient_conditions": "conditions"}
RECEPTION_TOOLS = {"book_appointment", "create_invoice"}
VISIT_FEE_INR = 500


def _same(value: Any) -> list[str]:
    return sorted(i.lower() for i in split_list(value))


def current_value(tool: str, arguments: dict) -> Any:
    """What the change would replace. Raises if it cannot be read."""
    r = GATEWAY.call("ehr", "get_patient", {"patient_id": arguments["patient_id"]}, "system")
    if not r.ok or not r.data:
        raise RuntimeError(r.error or "The patient was not found.")
    return r.data.get(FIELDS[tool]) if tool in FIELDS else None


def gate(tool: str, arguments: dict, before: Any) -> dict:
    """Fixed safety rules. If a check cannot run, the answer is block."""
    checks: list[dict] = []

    def add(name: str, ok: bool, text: str) -> None:
        checks.append({"name": name, "ok": ok, "text": text})

    if tool == "update_patient_medications":
        r = GATEWAY.call("safety", "check_medication_change",
                         {"patient_id": arguments["patient_id"], "medications": arguments["medications"]}, "system")
        if not r.ok:
            add("Medicine rules", False, f"The check could not run: {r.error}")
        else:
            serious = [i for i in r.data["new_issues"] if i["severity"] == "major"]
            text = "; ".join(f"{' + '.join(i['drugs'])}: {i['why']}" for i in serious)
            add("Medicine rules", not serious,
                text or f"No new serious problem. Problems solved: {len(r.data['solved_issues'])}.")
            unknown = r.data["not_in_rules"]
            add("Medicines known", not unknown, f"Not in the rules, so not checked: {', '.join(unknown)}" if unknown
                else "Every changed medicine is in the rules.")
    elif tool in ("update_patient_allergies", "update_patient_conditions"):
        field = FIELDS[tool]
        lost = [i for i in split_list(before) if i.lower() not in _same(arguments[field])]
        add(f"{field.capitalize()} kept", not lost, f"This would remove: {', '.join(lost)}" if lost else "Nothing is removed.")
    elif tool == "book_appointment":
        r = GATEWAY.call("scheduling", "get_slot", {"slot_id": arguments["slot_id"]}, "system")
        free = bool(r.ok and r.data and r.data["patient_id"] is None and r.data["in_future"])
        add("Slot is free", free, "The slot is free." if free else (r.error or "The slot is taken or in the past."))
    elif tool == "create_invoice":
        try:
            to_paise(arguments["amount_inr"])
            add("Amount is valid", True, f"{float(arguments['amount_inr']):g} rupees.")
        except (TypeError, ValueError) as exc:
            add("Amount is valid", False, str(exc))
    elif tool == "add_clinical_note":
        ok = 0 < len(str(arguments.get("note") or "").strip()) <= 4000
        add("Note is valid", ok, "The note can be saved." if ok else "The note is empty or too long.")
    else:
        add("Known change", False, f"{tool} may not be proposed.")
    return {"allowed": all(c["ok"] for c in checks), "checks": checks}


def propose(p: dict, proposed_by: str, run_id: str | None = None) -> dict:
    """Save a proposed change after the gate has looked at it."""
    control.require_running()
    arguments = p["arguments"]
    before = None
    try:
        before = current_value(p["tool"], arguments)
        verdict = gate(p["tool"], arguments, before)
    except RuntimeError as exc:
        verdict = {"allowed": False, "checks": [{"name": "Record readable", "ok": False, "text": str(exc)}]}
    row = fetch_one(
        "INSERT INTO proposals (run_id, patient_id, proposed_by, server, tool, arguments, title, reason, evidence, "
        "before, gate, status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (run_id, arguments["patient_id"], proposed_by, p["server"], p["tool"], Json(arguments), p["title"], p["reason"],
         Json(p.get("evidence") or []), Json(before), Json(verdict), "pending" if verdict["allowed"] else "blocked"))
    if row["status"] == "pending":       # the same change, proposed earlier, needs no second decision
        execute("UPDATE proposals SET status = 'stale', result = %s WHERE status = 'pending' AND id < %s AND patient_id = %s "
                "AND tool = %s AND arguments = %s",
                (Json({"error": f"Proposed again as number {row['id']}."}), row["id"], row["patient_id"], row["tool"], Json(arguments)))
    audit(proposed_by, "agent", "proposal." + row["status"], row["patient_id"], proposal=row["id"], title=row["title"])
    return row


def can_decide(row: dict, role: str) -> bool:
    return role == "doctor" or (role == "receptionist" and row["tool"] in RECEPTION_TOOLS)


def listing(role: str, status: str | None = None) -> list[dict]:
    rows = fetch_all(
        "SELECT p.*, t.name AS patient_name FROM proposals p LEFT JOIN patients t ON t.id = p.patient_id "
        "WHERE (%(s)s::text IS NULL OR p.status = %(s)s::text) ORDER BY p.id DESC LIMIT 200", {"s": status})
    rows = [r for r in rows if can_decide(r, role)]
    if role != "doctor":           # the reason for a visit can be clinical
        rows = [r | {"reason": "Visit", "arguments": {}, "evidence": []} for r in rows]
    return rows


def decide(proposal_id: int, approve: bool, note: str, user: dict) -> dict:
    row = fetch_one("SELECT * FROM proposals WHERE id = %s", (proposal_id,))
    if not row:
        raise LookupError("There is no such proposal.")
    if not can_decide(row, user["role"]):
        raise PermissionError("Your role may not decide this.")
    if approve:                        # rejecting is always possible
        control.require_running()
    status, result = ("approved" if approve else "rejected"), None
    # Claim it first: only one decision can win, even with two clicks at once.
    claimed = execute("UPDATE proposals SET status = %s, decided_by = %s, decided_at = now(), decision_note = %s "
                      "WHERE id = %s AND status = 'pending'", (status, user["email"], note, proposal_id))
    if not claimed:
        now = fetch_one("SELECT status FROM proposals WHERE id = %s", (proposal_id,))
        raise ValueError(f"This proposal is already {now['status']}.")
    if approve:
        status, result = _carry_out(row, user)
        execute("UPDATE proposals SET status = %s, result = %s WHERE id = %s", (status, Json(result), proposal_id))
    audit(user["email"], user["role"], "proposal." + status, row["patient_id"], proposal=proposal_id,
          title=row["title"], note=note, result=result)
    return fetch_one("SELECT * FROM proposals WHERE id = %s", (proposal_id,))


def _carry_out(row: dict, user: dict) -> tuple[str, dict]:
    tool, arguments = row["tool"], dict(row["arguments"])
    try:
        now = current_value(tool, arguments)
        if tool in FIELDS and _same(now) != _same(row["before"]):
            return "stale", {"error": "The record changed after this was proposed. Run the review again."}
        verdict = gate(tool, arguments, now)         # checked again, at the last moment
    except RuntimeError as exc:
        return "failed", {"error": str(exc)}
    if not verdict["allowed"]:
        return "blocked", {"error": "The safety gate blocked it.", "checks": verdict["checks"]}
    if tool == "book_appointment":
        arguments["booked_by"] = user["email"]
    if tool == "create_invoice":
        arguments["created_by"] = user["email"]
    if tool == "add_clinical_note":
        arguments["author"] = f"{row['proposed_by']}, approved by {user['email']}"
    r = GATEWAY.call(row["server"], tool, arguments, user["role"], approved=True)
    if not r.ok or r.data is None:
        return "failed", {"error": r.error or "Nothing was changed."}
    result = {"data": r.data, "ms": r.ms}
    if tool == "book_appointment":             # a fixed rule: a booked visit gets an invoice
        bill = GATEWAY.call("billing", "create_invoice", {
            "patient_id": arguments["patient_id"], "description": f"Visit with {r.data['doctor']}",
            "amount_inr": VISIT_FEE_INR, "created_by": user["email"]}, user["role"], approved=True)
        result["invoice"] = bill.data["invoice_id"] if bill.ok else f"No invoice was made: {bill.error}"
    return "approved", result
