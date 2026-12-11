"""Consultation Scribe: a conversation becomes a draft SOAP note.

SOAP = Subjective (what the patient says), Objective (what was measured),
Assessment (what the doctor thinks), Plan. Every line points to the lines of
the conversation it came from. A line that its source does not support is
removed. The doctor edits the draft, and it is saved only after approval.
"""

import os
import re
from typing import Any

from backend.agents import ai, approvals
from backend.mcp.gateway import GATEWAY
from backend.services.safety_service import find_drugs, split_list

SECTIONS = ("subjective", "objective", "assessment", "plan")
NUMBER = re.compile(r"\d+(?:\.\d+)?")

SAMPLE = """Doctor: Good morning Sara, what brings you in today?
Patient: I have had a bad sore throat for three days and a fever.
Patient: My chest also feels tight at night.
Doctor: Your temperature is 38.4 and your pulse is 96.
Doctor: Your throat is red and the glands are swollen.
Doctor: This looks like tonsillitis, and the night tightness may be your asthma.
Doctor: Let us start amoxicillin for the throat.
Doctor: Take paracetamol 500 mg for the fever.
Doctor: Please come back in 5 days, or sooner if breathing gets worse."""


def lines(transcript: str) -> list[dict]:
    """Numbered lines with the speaker, if one is given."""
    out = []
    for text in transcript.splitlines():
        text = text.strip()
        if not text:
            continue
        m = re.match(r"(doctor|dr|patient|pt|nurse)\b\.?\s*:\s*(.+)", text, re.IGNORECASE)
        who = {"d": "doctor", "p": "patient", "n": "nurse"}[m.group(1)[0].lower()] if m else "unknown"
        out.append({"n": len(out) + 1, "who": who, "text": m.group(2) if m else text})
    return out


# ------------------------------------------------------------ drafting

TOOL = ai.function("write_note", "Write the SOAP note.", ai._object(
    {s: ai._array(ai._object({"text": ai.TEXT, "lines": ai._array({"type": "integer"})}, ["text", "lines"])) for s in SECTIONS},
    list(SECTIONS)))


def _with_ai(said: list[dict]) -> dict:
    text = "\n".join(f"{l['n']}. {l['who']}: {l['text']}" for l in said)
    return ai._forced("Write a SOAP note from this conversation. Each entry lists the line numbers it comes from. "
                      "Leave a section empty if nothing was said. Add nothing that was not said.", text, TOOL)


OBJECTIVE = r"\b(temperature|pulse|blood pressure|bp|oxygen|weight|heart rate|red|swollen|clear|examin|normal|lungs?)\b"
ASSESSMENT = r"\b(looks like|i think|consistent with|likely|diagnos|may be|suspect)\b"
PLAN = r"\b(start|stop|continue|take|prescribe|come back|follow.?up|test|refer|book|avoid|rest|x-?ray)\b"


def _offline(said: list[dict]) -> dict:
    note: dict[str, list] = {s: [] for s in SECTIONS}
    for l in said:
        text = l["text"].lower()
        if l["who"] == "patient":
            section = "subjective"
        elif text.endswith("?"):
            continue
        elif re.search(ASSESSMENT, text):
            section = "assessment"
        elif re.search(PLAN, text):
            section = "plan"
        elif re.search(OBJECTIVE, text):
            section = "objective"
        else:
            continue
        note[section].append({"text": l["text"], "lines": [l["n"]]})
    return note


# ------------------------------------------------------------ checking

def problem(entry: Any, said: dict[int, dict]) -> str | None:
    if not isinstance(entry, dict) or not str(entry.get("text") or "").strip():
        return "It is empty."
    cited = entry.get("lines")
    if not isinstance(cited, list) or not cited or any(n not in said for n in cited):
        return "It does not point to a line of the conversation."
    source = " ".join(said[n]["text"] for n in cited).lower()
    for drug in find_drugs(entry["text"]):
        if drug not in source:
            return f"It names {drug}, which those lines do not."
    extra = set(NUMBER.findall(entry["text"])) - set(NUMBER.findall(source))
    if extra:
        return f"It gives a number that those lines do not ({min(extra)})."
    return None


NOT_START = r"\b(not|don't|do not|avoid|stop|never|allergic)\b"


def medicines_to_start(note: dict) -> list[str]:
    found = []
    for entry in note["plan"]:
        text = entry["text"].lower()
        if re.search(r"\b(start|take|prescribe|begin|give)\b", text) and not re.search(NOT_START, text):
            found += [d for d in find_drugs(text) if d not in found]
    return found


AUDIO_TYPES = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "mp4", "audio/mpeg": "mp3",
               "audio/wav": "wav", "audio/x-wav": "wav"}
HEARING = "A doctor and a patient talk in a hospital in India. Medicine names and numbers are spoken."


def transcribe(audio: bytes, content_type: str) -> str:
    """Speech to text with the AI provider's transcription model, so it works in any browser."""
    kind = (content_type or "").split(";")[0].strip().lower()
    if kind not in AUDIO_TYPES:
        raise ValueError("That kind of recording cannot be read.")
    reply = ai.client().audio.transcriptions.create(
        model=os.getenv("AI_TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe"),
        file=(f"consultation.{AUDIO_TYPES[kind]}", audio, kind), prompt=HEARING)
    return (reply.text or "").strip()


def draft(patient_id: str, transcript: str, role: str) -> dict:
    said = lines(transcript)
    by_number = {l["n"]: l for l in said}
    mode = "ai" if ai.available() else "offline"
    raw: dict = {}
    if mode == "ai":
        try:
            raw = _with_ai(said)
        except Exception:
            mode = "offline"
    if mode == "offline":
        raw = _offline(said)
    note, removed = {s: [] for s in SECTIONS}, []
    for section in SECTIONS:
        for entry in raw.get(section) or []:
            why = problem(entry, by_number)
            if why:
                removed.append({"section": section, "text": str((entry or {}).get("text", "")) if isinstance(entry, dict) else "", "why": why})
            else:
                note[section].append({"text": entry["text"].strip(), "lines": entry["lines"]})
    checks = []
    for drug in medicines_to_start(note):
        r = GATEWAY.call("safety", "check_new_drug", {"patient_id": patient_id, "drug": drug}, role)
        checks.append({"drug": drug, "checked": r.ok, "issues": r.data["issues"] if r.ok else [], "error": r.error})
    return {"mode": mode, "lines": said, "note": note, "removed": removed, "medicines": checks}


# ------------------------------------------------------------ sending for approval

def submit(patient_id: str, note: dict, medicines: list[str], user: dict) -> list[dict]:
    """The doctor's edited draft becomes proposals. Nothing is saved yet."""
    parts = [f"{s.capitalize()}: " + " ".join(t.strip() for t in note[s] if t.strip()) for s in SECTIONS if any(t.strip() for t in note[s])]
    who = f"Scribe, for {user['email']}"
    rows = [approvals.propose({"server": "ehr", "tool": "add_clinical_note", "title": "Save the consultation note",
                               "reason": "Written by the Scribe, edited by the doctor.", "evidence": [],
                               "arguments": {"patient_id": patient_id, "note": "\n".join(parts)}}, who)]
    r = GATEWAY.call("ehr", "get_patient", {"patient_id": patient_id}, user["role"])
    current = (r.data or {}).get("medications") if r.ok else None
    fine, risky = [], []
    for drug in dict.fromkeys(medicines):
        if r.ok and find_drugs(drug) and drug not in find_drugs(current):
            c = GATEWAY.call("safety", "check_new_drug", {"patient_id": patient_id, "drug": drug}, user["role"])
            danger = not c.ok or any(i["severity"] == "major" for i in c.data["issues"])
            (risky if danger else fine).append(drug)
    # Safe ones go together: each change holds the whole list, so a second one would be out of date.
    for drugs in ([fine] if fine else []) + [[d] for d in risky]:
        rows.append(approvals.propose({
            "server": "ehr", "tool": "update_patient_medications", "title": f"Add {' and '.join(drugs)} to the medicines",
            "reason": "Named in the plan of the consultation.", "evidence": [],
            "arguments": {"patient_id": patient_id,
                          "medications": "; ".join(split_list(current) + [d.capitalize() for d in drugs])}}, who))
    return rows
