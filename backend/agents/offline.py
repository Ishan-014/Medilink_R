"""The planner used when there is no AI key.

It follows fixed steps instead of reasoning, but uses the same MCP tools, the
same verifier and the same safety gate. The screen always says which one ran.
"""

import re
from typing import Any

from backend.services.safety_service import find_drugs, split_list


def wants_start(goal: str) -> bool:
    return bool(re.search(r"\b(start|give|prescribe|add|begin)\b", goal.lower()))


def plan(goal: str) -> list[str]:
    """Which specialists to ask. A narrow question does not need all of them."""
    text = goal.lower()
    if find_drugs(goal):
        return ["records", "safety"]
    if re.search(r"\b(book|appointment|slot|follow.?up)\b", text) and "review" not in text:
        return ["records", "care_gaps", "scheduling"]
    return ["records", "vitals", "safety", "care_gaps", "scheduling"]


def steps(agent: str, patient_id: str, goal: str, department: str | None) -> list[tuple[str, str, dict]]:
    pid = {"patient_id": patient_id}
    if agent == "records":
        return [("ehr", "get_patient_summary", pid), ("ehr", "get_lab_results", pid)]
    if agent == "safety":
        new = find_drugs(goal) if wants_start(goal) else []
        return [("safety", "review_medications", pid)] + [("safety", "check_new_drug", pid | {"drug": d}) for d in new]
    if agent == "vitals":
        return [("vitals", "get_vitals_trend", pid)]
    if agent == "care_gaps":
        return [("safety", "find_care_gaps", pid)]
    return [("scheduling", "list_patient_appointments", pid),
            ("scheduling", "find_slots", {"department": department, "limit": 3})]


def _finding(severity: str, title: str, detail: str, call_id: str) -> dict:
    return {"severity": severity, "title": title, "detail": detail, "evidence": [call_id]}


def issue_finding(issue: dict, call_id: str, prefix: str = "") -> dict:
    return _finding("critical" if issue["severity"] == "major" else "warning",
                    f"{prefix}{' + '.join(issue['drugs'])}: {issue['why']}", f"{issue['consider']}.", call_id)


def findings(results: list[Any]) -> list[dict]:
    found: list[dict] = []
    for r in results:
        if not r.ok:
            continue
        d = r.data
        if r.tool == "get_patient_summary" and d:
            found.append(_finding("info", f"Conditions: {d.get('conditions') or 'none recorded'}",
                                  f"Medicines: {d.get('medications') or 'none'}. "
                                  f"Allergies: {d.get('allergies') or 'none'}.", r.id))
        elif r.tool == "get_lab_results":
            seen = set()
            for row in d:                                # newest first
                if row["test_code"] not in seen and row["flag"] != "normal":
                    found.append(_finding("warning", f"{row['name']} is {row['flag']}: {row['value']:g} {row['unit']}".strip(),
                                          f"Measured on {row['taken_on']}.", r.id))
                seen.add(row["test_code"])
        elif r.tool == "get_vitals_trend":
            if not d:
                found.append(_finding("info", "No bedside readings", "This patient is not monitored.", r.id))
                continue
            now, first = d[0], d[-1]
            severity = {"low": "info", "medium": "warning", "high": "critical"}[now["level"]]
            detail = f"Because of: {', '.join(now['reasons'])}. " if now["reasons"] else ""
            if now["score"] > first["score"]:
                detail += f"It was {first['score']} earlier."
            if now["stale"]:
                severity, detail = "warning", f"The last reading is {now['hours_ago']} hours old. Do not rely on it."
            found.append(_finding(severity, f"Early warning score is {now['score']} ({now['level']})", detail.strip(), r.id))
        elif r.tool == "review_medications":
            found += [issue_finding(i, r.id) for i in d["issues"]]
            if not d["issues"]:
                found.append(_finding("info", "No problem found in the current medicines",
                                      "Checked against the demonstration rules only.", r.id))
            found += [_finding("warning", f"{m} is not in the safety rules", "It could not be checked.", r.id)
                      for m in d["not_in_rules"]]
        elif r.tool == "check_new_drug":
            found += [issue_finding(i, r.id, "If started, ") for i in d["issues"]]
            if not d["known"]:
                found.append(_finding("warning", f"{d['drug']} is not in the safety rules", "It could not be checked.", r.id))
            elif not d["issues"]:
                found.append(_finding("info", f"{d['drug']}: no new problem found",
                                      "Checked against the demonstration rules only.", r.id))
        elif r.tool == "find_care_gaps":
            for g in d["gaps"]:
                last = "None on record." if g["last_days_ago"] is None else f"Last one: {g['last_days_ago']} days ago."
                found.append(_finding("warning", f"{g['name']} test is overdue",
                                      f"Needed every {g['due_every_days']} days ({g['because']}). {last}", r.id))
            if not d["gaps"]:
                found.append(_finding("info", "No overdue tests found", "", r.id))
        elif r.tool == "list_patient_appointments":
            text = "; ".join(f"{a['when_local']} with {a['doctor']}" for a in d)
            found.append(_finding("info", f"Booked visits ahead: {len(d)}", text, r.id))
        elif r.tool == "find_slots" and d:
            found.append(_finding("info", f"Next free visit: {d[0]['when_local']}",
                                  f"{d[0]['doctor']}, {d[0]['department']}.", r.id))
    return found


def _drug_to_stop(issue: dict) -> str | None:
    """Only clear cases. Anything else is left to the doctor."""
    if issue["severity"] != "major":
        return None
    if issue["kind"] in ("allergy", "condition"):
        return issue["drugs"][0]
    if issue["kind"] == "interaction" and "stopping the NSAID" in issue["consider"]:
        return next((d for d in issue["drugs"] if d in ("ibuprofen", "naproxen", "diclofenac")), None)
    return None


def actions(patient: dict, goal: str, verified: list[dict], calls: list[Any]) -> list[dict]:
    """Changes to propose. Nothing here is carried out; a doctor decides."""
    proposals: list[dict] = []
    pid = patient["patient_id"]
    ok = [c for c in calls if c.ok]

    def first(tool: str) -> Any:
        return next((c for c in ok if c.tool == tool), None)

    def add(server: str, tool: str, title: str, reason: str, evidence: list[str], /, **arguments: Any) -> None:
        proposals.append({"server": server, "tool": tool, "title": title, "reason": reason, "evidence": evidence,
                          "arguments": {"patient_id": pid} | arguments})

    meds = split_list(patient.get("medications"))
    current = find_drugs(patient.get("medications"))
    if wants_start(goal):
        for drug in find_drugs(goal):
            if drug not in current:
                add("ehr", "update_patient_medications", f"Add {drug} to the medicines", "Asked for in the goal.",
                    [c.id for c in ok if c.tool == "check_new_drug" and c.data["drug"] == drug],
                    medications="; ".join(meds + [drug.capitalize()]))
    else:
        review = first("review_medications")
        for issue in review.data["issues"] if review else []:
            stop = _drug_to_stop(issue)
            if stop:
                add("ehr", "update_patient_medications", f"Remove {stop} from the medicines",
                    f"{' + '.join(issue['drugs'])}: {issue['why']}. {issue['consider']}.", [review.id],
                    medications="; ".join(m for m in meds if stop not in find_drugs(m)))
                break                                    # one medicine change at a time
    alerts = [f for f in verified if f["severity"] == "critical"]
    if alerts:
        add("ehr", "add_clinical_note", "Add a safety note to the record", f"{len(alerts)} critical finding(s).",
            sorted({e for f in alerts for e in f["evidence"]}),
            note="Care team review: " + " | ".join(f"{f['title']}. {f['detail']}" for f in alerts))
    slots, gaps, booked = first("find_slots"), first("find_care_gaps"), first("list_patient_appointments")
    due = ", ".join(g["name"] for g in gaps.data["gaps"]) if gaps else ""
    asked = re.search(r"\bbook\b", goal.lower())
    if slots and slots.data and booked and not booked.data and (alerts or due or asked):
        slot = slots.data[0]
        reason = f"Overdue tests: {due}" if due else "Follow-up on critical findings" if alerts else "Asked for in the goal"
        add("scheduling", "book_appointment", f"Book a visit: {slot['when_local']} with {slot['doctor']}", reason + ".",
            [slots.id] + ([gaps.id] if due else []), slot_id=slot["slot_id"], reason=reason)
    return proposals


def summarize(patient: dict, goal: str, verified: list[dict], proposals: list[dict], missing: list[str]) -> str:
    critical = [f for f in verified if f["severity"] == "critical"]
    warnings = [f for f in verified if f["severity"] == "warning"]
    waiting = sum(p["status"] == "pending" for p in proposals)
    blocked = sum(p["status"] == "blocked" for p in proposals)
    lines = [f"{patient.get('name')}: {len(critical)} critical and {len(warnings)} warning finding(s)."]
    if critical:
        lines.append("Most urgent: " + "; ".join(f["title"] for f in critical[:3]) + ".")
    if waiting:
        lines.append(f"{waiting} change(s) wait for a doctor's decision.")
    if blocked:
        lines.append(f"{blocked} change(s) were blocked by the safety gate.")
    if missing:
        lines.append("Not checked: " + ", ".join(missing) + ". Do not read this as safe.")
    return " ".join(lines)
