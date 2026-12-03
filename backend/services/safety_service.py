"""Medicine safety rules. Plain code, no AI, so the result is always the same.

This is a small demonstration set. A medicine that is not listed here is
reported as "unknown", never as "safe".
"""

import re
from datetime import date
from typing import Any

from backend.db import fetch_all
from backend.services.patient_service import get_patient

# medicine -> groups it belongs to
DRUGS: dict[str, set[str]] = {
    "warfarin": {"anticoagulant"}, "apixaban": {"anticoagulant"},
    "ibuprofen": {"nsaid"}, "naproxen": {"nsaid"}, "diclofenac": {"nsaid"}, "aspirin": {"nsaid", "antiplatelet"},
    "clopidogrel": {"antiplatelet"},
    "paracetamol": set(), "cetirizine": set(), "levothyroxine": set(), "salbutamol": set(), "amlodipine": set(),
    "omeprazole": set(), "insulin": set(), "furosemide": {"diuretic"},
    "amoxicillin": {"penicillin"}, "penicillin": {"penicillin"}, "flucloxacillin": {"penicillin"},
    "cefalexin": {"cephalosporin"}, "clarithromycin": {"macrolide"}, "azithromycin": set(), "doxycycline": set(),
    "co-trimoxazole": {"sulfa"}, "sulfamethoxazole": {"sulfa"},
    "simvastatin": {"statin"}, "atorvastatin": {"statin"},
    "lisinopril": {"ace inhibitor"}, "ramipril": {"ace inhibitor"}, "spironolactone": {"potassium-sparing"},
    "propranolol": {"beta blocker"}, "atenolol": {"beta blocker"}, "metformin": set(), "digoxin": set(),
    "sertraline": {"ssri"}, "fluoxetine": {"ssri"}, "tramadol": {"opioid"}, "sumatriptan": {"triptan"},
}

# (a, b, severity, what can happen, what to consider). a and b: medicine or group.
INTERACTIONS = [
    ("anticoagulant", "nsaid", "major", "Serious bleeding risk", "Consider stopping the NSAID; paracetamol may suit"),
    ("anticoagulant", "antiplatelet", "major", "Serious bleeding risk", "Confirm both are intended"),
    ("simvastatin", "macrolide", "major", "Muscle breakdown risk", "Consider pausing the statin during the antibiotic"),
    ("warfarin", "macrolide", "major", "Raises INR", "Consider another antibiotic or check INR early"),
    ("warfarin", "sulfa", "major", "Raises INR", "Consider another antibiotic"),
    ("ace inhibitor", "potassium-sparing", "major", "High potassium", "Check potassium"),
    ("ace inhibitor", "nsaid", "moderate", "Kidney injury risk", "Check kidney function"),
    ("ssri", "tramadol", "major", "Serotonin syndrome", "Consider another pain medicine"),
    ("ssri", "nsaid", "moderate", "Stomach bleeding risk", "Consider stomach protection"),
]

# (word in the conditions, medicine or group, severity, reason, what to consider)
CONDITION_RULES = [
    ("asthma", "beta blocker", "major", "Can trigger a severe asthma attack", "Consider a non-beta-blocker option"),
    ("heart failure", "nsaid", "major", "Can worsen heart failure", "Consider paracetamol"),
    ("kidney disease", "nsaid", "major", "Can worsen kidney function", "Consider paracetamol"),
]

# (test, comparison, limit, medicine or group, severity, reason, what to consider)
LAB_RULES = [
    ("EGFR", "<", 30, "metformin", "major", "Kidney function too low for metformin", "Review metformin"),
    ("POTASSIUM", ">", 5.5, "potassium-sparing", "major", "Potassium already high", "Review the potassium-sparing medicine"),
    ("POTASSIUM", ">", 5.5, "ace inhibitor", "moderate", "Potassium already high", "Review dose, recheck potassium"),
    ("INR", ">", 4, "warfarin", "major", "INR above a safe range", "Review warfarin dose, recheck INR"),
]

# allergy word -> medicine groups to avoid
ALLERGY_GROUPS = {"penicillin": {"penicillin"}, "amoxicillin": {"penicillin"}, "sulfa": {"sulfa"},
                  "nsaid": {"nsaid"}, "aspirin": {"nsaid"}, "ibuprofen": {"nsaid"}}

RANGES = {  # test: (low, high, display name)
    "INR": (2.0, 3.0, "INR"), "HBA1C": (None, 7.0, "HbA1c"), "EGFR": (60, None, "eGFR"),
    "POTASSIUM": (3.5, 5.3, "Potassium"), "CREATININE": (None, 110, "Creatinine"), "TSH": (0.4, 4.0, "TSH"),
    "LDL": (None, 3.0, "LDL cholesterol"), "HEMOGLOBIN": (12.0, 17.5, "Hemoglobin"),
}

# (word in conditions or medicines, test needed, at least every N days)
CARE_RULES = [("diabetes", "HBA1C", 180), ("warfarin", "INR", 30), ("kidney disease", "EGFR", 180),
              ("hypothyroidism", "TSH", 365), ("statin", "LDL", 365), ("heart failure", "POTASSIUM", 90)]


def find_drugs(text: str | None) -> list[str]:
    words = (text or "").lower()
    return [name for name in DRUGS if re.search(rf"\b{re.escape(name)}\b", words)]


def split_list(text: str | None) -> list[str]:
    items = [p.strip() for p in re.split(r"[;,\n]", text or "") if p.strip()]
    return [i for i in items if i.lower() not in ("none", "none known", "nil", "no known allergies")]


def _is(drug: str, key: str) -> bool:
    return drug == key or key in DRUGS.get(drug, set())


def _issue(kind: str, severity: str, drugs: list[str], why: str, consider: str) -> dict:
    return {"kind": kind, "severity": severity, "drugs": drugs, "why": why, "consider": consider}


def lab_results(patient_id: str) -> list[dict]:
    rows = fetch_all("SELECT test_code, value, unit, taken_on FROM lab_results WHERE patient_id = %s "
                     "ORDER BY taken_on DESC, id DESC", (patient_id,))
    for row in rows:
        low, high, name = RANGES.get(row["test_code"], (None, None, row["test_code"]))
        value = row["value"] = float(row["value"])
        row["name"] = name
        row["flag"] = "low" if low is not None and value < low else "high" if high is not None and value > high else "normal"
        row["days_ago"] = (date.today() - row["taken_on"]).days
        row["taken_on"] = row["taken_on"].isoformat()
    return rows


def _latest(patient_id: str) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for row in lab_results(patient_id):
        latest.setdefault(row["test_code"], row)
    return latest


def problems(drugs: list[str], allergies: str | None, conditions: str | None, labs: dict[str, dict]) -> list[dict]:
    """Every rule broken by this list of medicines."""
    found = []
    for allergy, groups in ALLERGY_GROUPS.items():
        if re.search(rf"\b{allergy}", (allergies or "").lower()):
            for drug in drugs:
                if (DRUGS.get(drug, set()) & groups or drug == allergy) and not any(
                        i["kind"] == "allergy" and i["drugs"] == [drug] for i in found):
                    found.append(_issue("allergy", "major", [drug], f"Recorded allergy: {allergies}", "Do not give; choose another medicine"))
    for a in split_list(allergies):                      # an allergy to a medicine by its own name
        for drug in drugs:
            if re.search(rf"\b{re.escape(drug)}\b", a.lower()) and not any(i["kind"] == "allergy" and i["drugs"] == [drug] for i in found):
                found.append(_issue("allergy", "major", [drug], f"Recorded allergy: {a}", "Do not give; choose another medicine"))
    for a, b, severity, why, consider in INTERACTIONS:
        for x in drugs:
            for y in drugs:
                if x != y and _is(x, a) and _is(y, b):
                    found.append(_issue("interaction", severity, sorted([x, y]), why, consider))
    for word, key, severity, why, consider in CONDITION_RULES:
        if word in (conditions or "").lower():
            found += [_issue("condition", severity, [d], f"{why} ({word})", consider) for d in drugs if _is(d, key)]
    for test, sign, limit, key, severity, why, consider in LAB_RULES:
        row = labs.get(test)
        if row and (row["value"] < limit if sign == "<" else row["value"] > limit):
            found += [_issue("lab", severity, [d], f"{why} ({row['name']} {row['value']:g})", consider) for d in drugs if _is(d, key)]
    unique = {(i["kind"], tuple(i["drugs"]), i["why"]): i for i in found}
    return sorted(unique.values(), key=lambda i: (i["severity"] != "major", i["kind"], i["drugs"]))


def _patient(patient_id: str) -> dict:
    patient = get_patient(patient_id)
    if not patient:
        raise ValueError(f"Patient {patient_id} was not found.")
    return patient


def _unknown(text: str | None) -> list[str]:
    return [item for item in split_list(text) if not find_drugs(item)]


def review_medications(patient_id: str) -> dict[str, Any]:
    p = _patient(patient_id)
    drugs = find_drugs(p.get("medications"))
    return {"patient_id": p["id"], "medications": p.get("medications"), "allergies": p.get("allergies"),
            "issues": problems(drugs, p.get("allergies"), p.get("conditions"), _latest(p["id"])),
            "not_in_rules": _unknown(p.get("medications"))}


def compare(old_list: str | None, new_list: str | None, allergies: str | None, conditions: str | None,
            labs: dict[str, dict]) -> dict[str, Any]:
    """What a new medicine list would add to, and remove from, the problems of the old one."""
    old = problems(find_drugs(old_list), allergies, conditions, labs)
    new = problems(find_drugs(new_list), allergies, conditions, labs)
    before = {i.lower() for i in split_list(old_list)}
    return {"new_issues": [i for i in new if i not in old], "solved_issues": [i for i in old if i not in new],
            "remaining_issues": [i for i in new if i in old],
            "not_in_rules": [i for i in _unknown(new_list) if i.lower() not in before]}


def check_medication_change(patient_id: str, medications: str) -> dict[str, Any]:
    p = _patient(patient_id)
    return {"patient_id": p["id"]} | compare(p.get("medications"), medications, p.get("allergies"), p.get("conditions"),
                                             _latest(p["id"]))


def check_new_drug(patient_id: str, drug: str) -> dict[str, Any]:
    p = _patient(patient_id)
    known = find_drugs(drug)
    if not known:
        return {"patient_id": p["id"], "drug": drug, "known": False, "issues": [],
                "note": "Not in the safety rules. It could not be checked."}
    current = find_drugs(p.get("medications"))
    everything = problems(list(dict.fromkeys(current + known)), p.get("allergies"), p.get("conditions"), _latest(p["id"]))
    # All problems with this medicine, also when the patient takes it already.
    return {"patient_id": p["id"], "drug": drug, "known": True, "issues": [i for i in everything if set(known) & set(i["drugs"])],
            "note": "The patient takes this already." if set(known) <= set(current) else None}


def find_care_gaps(patient_id: str) -> dict[str, Any]:
    p = _patient(patient_id)
    text = f"{p.get('conditions') or ''} {p.get('medications') or ''}".lower()
    latest = _latest(p["id"])
    gaps = []
    for word, test, every in CARE_RULES:
        if word not in text:
            continue
        row = latest.get(test)
        if row is None or row["days_ago"] > every:
            gaps.append({"test": test, "name": RANGES[test][2], "because": word, "due_every_days": every,
                         "last_days_ago": row["days_ago"] if row else None})
    return {"patient_id": p["id"], "gaps": gaps}
