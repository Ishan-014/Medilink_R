"""Checks every finding before anyone sees it as true. Plain code, no AI.

A finding is kept only if
* it points to a tool call that really happened and worked,
* each medicine, number, date and patient ID it mentions appears in that evidence.

It also looks the other way: a danger the safety rules found must not be lost.
"""

import json
import re
from typing import Any

from backend.agents.offline import issue_finding
from backend.agents.team import SEVERITIES
from backend.services.safety_service import find_drugs

DATE = re.compile(r"\d{4}-\d\d-\d\d")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
STATED = re.compile(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?")       # not the 1 in HbA1c


def _numbers(text: str) -> set[float]:
    return {float(n) for n in NUMBER.findall(text)}


def check(finding: dict, patient_id: str, goal: str, calls: dict[str, Any]) -> str | None:
    """Why the finding cannot be trusted, or None."""
    if finding.get("severity") not in SEVERITIES or not isinstance(finding.get("title"), str) or not finding["title"]:
        return "It is not a complete finding."
    evidence = finding.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        return "It gives no evidence."
    cited = [calls.get(e) if isinstance(e, str) else None for e in evidence]
    if any(c is None or not c.ok for c in cited):
        return "It points to a tool call that did not happen or failed."

    text = f"{finding['title']} {finding.get('detail') or ''}"
    proof = json.dumps([[c.data, c.arguments] for c in cited], default=str, ensure_ascii=False) + " " + goal
    for drug in find_drugs(text):
        if drug not in proof.lower():
            return f"It names {drug}, which is not in its evidence."
    for other in re.findall(r"PAT-\w+", text):
        if other != patient_id:
            return f"It mentions another patient ({other})."
    for day in DATE.findall(text):
        if day not in proof:
            return f"It gives a date that is not in its evidence ({day})."
    counts = {float(len(c.data)) for c in cited if isinstance(c.data, list)}      # "3 visits" may be counted
    extra = {float(n) for n in STATED.findall(DATE.sub(" ", text))} - _numbers(proof) - counts
    if extra:
        return f"It gives a number that is not in its evidence ({min(extra):g})."
    return None


def missed(findings: list[dict], calls: list[Any]) -> list[dict]:
    """Serious safety results that no finding mentions."""
    added: list[dict] = []
    for c in calls:
        if not c.ok or c.tool not in ("review_medications", "check_new_drug"):
            continue
        for issue in c.data["issues"]:
            if issue["severity"] != "major":
                continue
            named = any(f["severity"] != "info" and c.id in f["evidence"]
                        and set(issue["drugs"]) <= set(find_drugs(f"{f['title']} {f.get('detail') or ''}"))
                        for f in findings + added)
            if not named:
                added.append(issue_finding(issue, c.id) | {"agent": "verifier"})
    return added
