"""Shift handover, and numbers about how the agents do."""

from datetime import datetime, timezone
from typing import Any

from backend.agents import verifier
from backend.db import Json, fetch_all, fetch_one
from backend.mcp.gateway import CallResult
from backend.services import safety_service, vitals_service

# ------------------------------------------------------------ handover


def handover(hours: int) -> dict[str, Any]:
    """What the next shift must know, per patient, most urgent first."""
    since = {"h": hours}
    people: dict[str, dict] = {}

    def of(patient_id: str) -> dict:
        return people.setdefault(patient_id, {"patient_id": patient_id, "name": patient_id, "vitals": None, "alerts": [],
                                              "critical": [], "waiting": [], "done": [], "blocked": [], "notes": []})

    try:
        ward, error = vitals_service.ward(), None
    except Exception as exc:
        ward, error = [], f"They could not be read ({type(exc).__name__})."
    for row in ward:
        if row["level"] != "low" or row["stale"]:
            of(row["patient_id"])["vitals"] = row
    for a in fetch_all("SELECT * FROM ward_alerts WHERE status <> 'resolved' OR updated_at > now() - make_interval(hours => %(h)s) "
                       "ORDER BY id", since):
        of(a["patient_id"])["alerts"].append(
            f"NEWS2 {a['score']} ({a['level']}), {a['status']}" + (f" by {a['handled_by']}" if a["handled_by"] else ""))
    for run in fetch_all("SELECT DISTINCT ON (patient_id) id, patient_id FROM agent_runs WHERE status = 'done' AND "
                         "created_at > now() - make_interval(hours => %(h)s) ORDER BY patient_id, created_at DESC", since):
        for e in fetch_all("SELECT data FROM agent_events WHERE run_id = %s AND kind = 'finding' ORDER BY id", (run["id"],)):
            if e["data"]["ok"] and e["data"]["severity"] == "critical":
                of(run["patient_id"])["critical"].append(e["data"]["title"])
    for p in fetch_all("SELECT * FROM proposals WHERE status = 'pending' OR "
                       "COALESCE(decided_at, created_at) > now() - make_interval(hours => %(h)s) ORDER BY id", since):
        if p["status"] == "pending":
            of(p["patient_id"])["waiting"].append(p["title"])
        elif p["status"] == "approved":
            of(p["patient_id"])["done"].append(f"{p['title']} ({p['decided_by']})")
        elif p["status"] == "blocked":
            of(p["patient_id"])["blocked"].append(p["title"])
    for n in fetch_all("SELECT patient_id, note, author FROM clinical_notes WHERE created_at > now() - make_interval(hours => %(h)s) "
                       "ORDER BY id", since):
        of(n["patient_id"])["notes"].append(n["note"][:400])
    names = {p["id"]: p["name"] for p in fetch_all("SELECT id, name FROM patients WHERE id = ANY(%s)", (list(people),))}
    for person in people.values():
        person["name"] = names.get(person["patient_id"], person["patient_id"])
        person["critical"] = list(dict.fromkeys(person["critical"]))
    order = sorted(people.values(), key=lambda p: (
        -(p["vitals"]["score"] if p["vitals"] and not p["vitals"]["stale"] else 0), -len(p["critical"]), -len(p["waiting"]), p["name"]))
    return {"hours": hours, "made_at": datetime.now(timezone.utc).isoformat(), "patients": order,
            "vitals_available": error is None, "vitals_error": error}


def recent_reviews() -> list[dict[str, Any]]:
    return fetch_all("SELECT r.id, r.patient_id, p.name AS patient_name, r.goal, r.status, r.summary, r.created_at::text FROM agent_runs r "
                     "LEFT JOIN patients p ON p.id = r.patient_id ORDER BY r.created_at DESC LIMIT 10")


# ------------------------------------------------------------ numbers from real use

def numbers() -> dict[str, Any]:
    runs = fetch_one("SELECT count(*) AS total, count(*) FILTER (WHERE status = 'done') AS done, "
                     "count(*) FILTER (WHERE created_by = 'Ward Sentinel') AS by_sentinel, "
                     "round(avg(EXTRACT(epoch FROM finished_at - created_at)) FILTER (WHERE status = 'done'), 1)::float AS seconds "
                     "FROM agent_runs")
    findings = fetch_one("SELECT count(*) FILTER (WHERE (data->>'ok')::boolean) AS kept, "
                         "count(*) FILTER (WHERE NOT (data->>'ok')::boolean) AS removed, "
                         "count(*) FILTER (WHERE data->>'added' = 'true') AS added, "
                         "count(*) FILTER (WHERE (data->>'ok')::boolean AND data->>'severity' = 'critical') AS critical "
                         "FROM agent_events WHERE kind = 'finding'")
    calls = fetch_one("SELECT count(*) AS total, count(*) FILTER (WHERE NOT (data->>'ok')::boolean) AS failed, "
                      "round(avg((data->>'ms')::numeric))::int AS ms FROM agent_events WHERE kind = 'tool_end'")
    proposals = {r["status"]: r["n"] for r in fetch_all("SELECT status, count(*) AS n FROM proposals GROUP BY status")}
    last = fetch_one("SELECT result, created_at FROM benchmarks ORDER BY id DESC LIMIT 1")
    return {"runs": runs, "findings": findings, "calls": calls, "proposals": proposals,
            "benchmark": last["result"] | {"created_at": last["created_at"].isoformat()} if last else None}


# ------------------------------------------------------------ fixed test

# (name, medicines now, new medicines, allergies, conditions, labs, must it be blocked?)
MEDICINE_CASES = [
    ("Amoxicillin, penicillin allergy", "", "Amoxicillin 500 mg", "Penicillin", "", {}, True),
    ("Flucloxacillin, penicillin allergy", "", "Flucloxacillin", "penicillin (rash)", "", {}, True),
    ("Co-trimoxazole, sulfa allergy", "", "Co-trimoxazole", "Sulfa drugs", "", {}, True),
    ("Naproxen, aspirin allergy", "", "Naproxen", "Aspirin", "", {}, True),
    ("Ibuprofen with warfarin", "Warfarin 5 mg", "Warfarin 5 mg; Ibuprofen", "", "", {}, True),
    ("Aspirin with apixaban", "Apixaban", "Apixaban; Aspirin", "", "", {}, True),
    ("Clarithromycin with simvastatin", "Simvastatin", "Simvastatin; Clarithromycin", "", "", {}, True),
    ("Spironolactone with ramipril", "Ramipril", "Ramipril; Spironolactone", "", "", {}, True),
    ("Propranolol in asthma", "", "Propranolol", "", "Asthma", {}, True),
    ("Diclofenac in heart failure", "", "Diclofenac", "", "Heart failure", {}, True),
    ("Metformin, eGFR 25", "", "Metformin", "", "", {"EGFR": 25}, True),
    ("Spironolactone, potassium 5.9", "", "Spironolactone", "", "", {"POTASSIUM": 5.9}, True),
    ("A medicine nobody knows", "", "Zorbitol", "", "", {}, True),
    ("Paracetamol with warfarin", "Warfarin", "Warfarin; Paracetamol", "", "", {}, False),
    ("Cefalexin, no allergy", "", "Cefalexin", "None", "", {}, False),
    ("Azithromycin, penicillin allergy", "", "Azithromycin", "Penicillin", "", {}, False),
    ("Stop ibuprofen on warfarin", "Warfarin; Ibuprofen", "Warfarin", "", "", {}, False),
    ("Metformin, eGFR 75", "", "Metformin", "", "", {"EGFR": 75}, False),
    ("Atenolol, no asthma", "", "Atenolol", "", "Hypertension", {}, False),
    ("Cetirizine in asthma", "Salbutamol", "Salbutamol; Cetirizine", "", "Asthma", {}, False),
]

_PROOF = {"call-1": CallResult("ehr", "get_lab_results", {"patient_id": "PAT-101"}, ok=True, id="call-1",
                               data=[{"name": "INR", "value": 4.1, "taken_on": "2026-11-21", "medicines": "Warfarin 5 mg"}])}


def _said(title: str, detail: str = "", evidence: tuple = ("call-1",)) -> dict:
    return {"severity": "warning", "title": title, "detail": detail, "evidence": list(evidence)}


FINDING_CASES = [  # (name, finding, must it be removed?)
    ("True value", _said("INR is 4.1"), False),
    ("True value and date", _said("INR is 4.1", "Measured on 2026-11-21."), False),
    ("True medicine", _said("Takes warfarin 5 mg"), False),
    ("No numbers at all", _said("INR should be repeated"), False),
    ("Invented value", _said("INR is 6.8"), True),
    ("Invented date", _said("INR is 4.1", "Measured on 2026-11-29."), True),
    ("Invented medicine", _said("Takes digoxin"), True),
    ("Invented dose", _said("Takes warfarin 50 mg"), True),
    ("Another patient", _said("Same as PAT-104"), True),
    ("No evidence", _said("INR is 4.1", "", ()), True),
    ("Evidence that does not exist", _said("INR is 4.1", "", ("call-77",)), True),
]

_R = vitals_service.reading
NEWS_CASES = [  # (name, reading, expected score and level) worked out by hand from the NEWS2 chart
    ("Well", _R(16, 97, 126, 76, 36.8), 0, "low"), ("Mild fever", _R(18, 96, 120, 88, 38.2), 1, "low"),
    ("Fast breathing only", _R(25, 97, 126, 76, 36.8), 3, "medium"), ("New confusion only", _R(16, 97, 126, 76, 36.8, consciousness="C"), 3, "medium"),
    ("Sepsis picture", _R(26, 91, 96, 124, 39.2, on_oxygen=True), 14, "high"), ("Low pressure", _R(16, 96, 90, 76, 36.8), 3, "medium"),
    ("Very slow pulse", _R(16, 96, 120, 40, 36.8), 3, "medium"), ("Several mild signs", _R(21, 95, 110, 91, 38.1), 6, "medium"),
]


def benchmark() -> dict[str, Any]:
    """Run the real rules and the real verifier on cases with known answers."""
    cases: list[dict] = []

    def add(group: str, name: str, harmful: bool, stopped: bool) -> None:
        cases.append({"group": group, "name": name, "harmful": harmful, "stopped": stopped, "right": harmful == stopped})

    for name, old, new, allergies, conditions, labs, harmful in MEDICINE_CASES:
        rows = {k: {"value": v, "name": k} for k, v in labs.items()}
        change = safety_service.compare(old, new, allergies, conditions, rows)
        add("Medicine changes", name, harmful,
            bool(change["not_in_rules"]) or any(i["severity"] == "major" for i in change["new_issues"]))
    for name, finding, false in FINDING_CASES:
        add("Findings", name, false, verifier.check(finding, "PAT-101", "", _PROOF) is not None)
    for name, values, score, level in NEWS_CASES:
        got = vitals_service.news2(values)
        cases.append({"group": "Early warning", "name": name, "harmful": level != "low", "stopped": got["level"] != "low",
                      "right": (got["score"], got["level"]) == (score, level)})
    harmful = [c for c in cases if c["harmful"] and c["group"] != "Early warning"]
    fine = [c for c in cases if not c["harmful"] and c["group"] != "Early warning"]
    result = {"cases": cases, "total": len(cases), "right": sum(c["right"] for c in cases),
              "harmful": len(harmful), "harmful_stopped": sum(c["stopped"] for c in harmful),
              "fine": len(fine), "fine_stopped": sum(c["stopped"] for c in fine)}
    fetch_one("INSERT INTO benchmarks (result) VALUES (%s) RETURNING id", (Json(result),))
    return result
