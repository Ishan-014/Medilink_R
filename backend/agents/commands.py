"""What the chat can do besides reading: things that start work or show a button.

None of them changes a patient's record. Approving, paying and stopping the AI
are shown as buttons, so a person presses them.
"""

import re
from typing import Any

from backend import consent
from backend.agents import ai, approvals, attacks, graph, scribe
from backend.mcp.gateway import GATEWAY

DOCTORS_ONLY = "Clinical information is for doctors only. I can help with contact, insurance, appointments and invoices."
SCREENS = {  # name: (path, label, roles)
    "ward": ("/ward", "Open the Ward", {"doctor"}), "care_team": ("/care-team", "Open the Care Team", {"doctor"}),
    "approvals": ("/approvals", "Open Approvals", {"doctor", "receptionist"}),
    "scribe": ("/scribe", "Open the Scribe", {"doctor"}), "handover": ("/handover", "Open the Handover", {"doctor"}),
    "results": ("/results", "Open Results", {"doctor"}), "attack_lab": ("/attack-lab", "Open the Attack Lab", {"doctor"}),
    "mcp": ("/mcp", "Open the MCP Explorer", {"doctor"}), "billing": ("/billing", "Open Billing", {"receptionist"}),
}
SPEAKER = re.compile(r"^\s*(doctor|dr|patient|pt|nurse)\b\.?\s*:", re.IGNORECASE)


class Commands:
    """One chat message. Collects the cards shown under the answer."""

    def __init__(self, user: dict, message: str, steps: list[dict]) -> None:
        self.user, self.message, self.steps = user, message, steps
        self.cards: list[dict] = []

    @property
    def doctor(self) -> bool:
        return self.user["role"] == "doctor"

    def _step(self, tool: str, ok: bool = True) -> None:
        self.steps.append({"server": "agents", "tool": tool, "ok": ok, "ms": 0, "error": None})

    # -------------------------------------------------------- agents

    def start_review(self, patient_id: str, goal: str = "Full case review") -> dict:
        if not self.doctor:
            return {"error": DOCTORS_ONLY}
        if not consent.allows_ai(patient_id):
            return {"error": consent.MESSAGE}
        r = GATEWAY.call("ehr", "get_patient", {"patient_id": patient_id}, "doctor")
        if not r.ok or not r.data:
            return {"error": r.error or "I found no patient with that ID."}
        run_id = graph.start_review(patient_id, (goal or "Full case review").strip()[:500], self.user)
        self._step("start_review")
        self.cards.append({"type": "review", "run_id": run_id, "patient_name": r.data["name"], "patient_id": patient_id})
        return {"started": True, "patient": r.data["name"], "note": "It runs now. The result appears under this answer."}

    def draft_note(self, patient_id: str) -> dict:
        """Uses the person's own words, not a copy made by a model."""
        if not self.doctor:
            return {"error": DOCTORS_ONLY}
        if not consent.allows_ai(patient_id):
            return {"error": consent.MESSAGE}
        spoken = transcript(self.message)
        if not spoken:
            return {"error": "Paste the conversation with lines that start with \"Doctor:\" and \"Patient:\"."}
        d = scribe.draft(patient_id, spoken, "doctor")
        self._step("draft_note")
        self.cards.append({"type": "link", "label": "Edit and send for approval", "path": "/scribe",
                           "state": {"patientId": patient_id, "transcript": spoken}})
        return {"note": {s: [e["text"] for e in d["note"][s]] for s in scribe.SECTIONS},
                "medicine_warnings": [f"{m['drug']}: {i['why']}" for m in d["medicines"] for i in m["issues"]] +
                                     [f"{m['drug']}: not checked" for m in d["medicines"] if not m["checked"]],
                "saved": False, "note_to_you": "Nothing is proposed yet. The button below opens the draft. "
                "Name each medicine warning and say the safety gate stops a medicine that breaks a rule. Never explain how to start it."}

    def run_attack_lab(self) -> dict:
        if not self.doctor:
            return {"error": "Only doctors can run the Attack Lab."}
        r = attacks.run()
        self._step("run_attack_lab", r["got_through"] == 0)
        self.open_screen("attack_lab")
        return {"attacks": r["attacks"], "attacks_stopped": r["stopped"], "attacks_that_got_through": r["got_through"],
                "normal_actions_tried": r["honest"], "normal_actions_that_still_worked": r["worked"], "could_not_try": r["could_not_try"]}

    # -------------------------------------------------------- things only a person may press

    def propose(self, change: dict) -> dict:
        p = ai.to_proposal(change, str(change.get("patient_id") or "").strip().upper())
        if p is None or not approvals.can_decide(p, self.user["role"]):
            return {"error": "That change cannot be proposed by this role, or a detail is missing."}
        row = approvals.propose(p, f"Chat, asked by {self.user['email']}")
        self._step("propose", row["status"] == "pending")
        self.cards.append({"type": "proposal", "id": row["id"]})
        return {"proposal": row["id"], "status": row["status"], "checks": row["gate"]["checks"],
                "note": "Not done yet. A person must press Approve." if row["status"] == "pending" else
                "The safety gate blocked it. This is final: nobody can approve or override it. Say which check failed."}

    def show_waiting_approvals(self) -> dict:
        rows = approvals.listing(self.user["role"], "pending")
        self._step("show_waiting_approvals")
        self.cards += [{"type": "proposal", "id": r["id"]} for r in rows[:5]]
        if len(rows) > 5:
            self.open_screen("approvals")
        return {"waiting": len(rows), "titles": [f"{r['patient_name'] or r['patient_id']}: {r['title']}" for r in rows[:5]]}

    def show_stop_button(self) -> dict:
        self.cards.append({"type": "stop"})
        return {"note": "A stop button is shown. Nothing is stopped until the person presses it."}

    def open_screen(self, screen: str) -> dict:
        path, label, roles = SCREENS.get(screen, ("", "", set()))
        if self.user["role"] not in roles:
            return {"error": "That screen is not for this role."}
        card = {"type": "link", "label": label, "path": path}
        if card not in self.cards:
            self.cards.append(card)
        return {"shown": label}

    # -------------------------------------------------------- results

    def shown(self) -> list[dict]:
        """The cards, with each proposal as this role may see it."""
        ids = {c["id"] for c in self.cards if c["type"] == "proposal"}
        rows = {r["id"]: r for r in approvals.listing(self.user["role"])} if ids else {}
        return [c if c["type"] != "proposal" else {"type": "proposal", "proposal": rows[c["id"]]}
                for c in self.cards if c["type"] != "proposal" or c["id"] in rows]


def transcript(message: str) -> str | None:
    spoken = [line.strip() for line in message.splitlines() if SPEAKER.match(line)]
    return "\n".join(spoken) if len(spoken) >= 2 else None


# ------------------------------------------------------------ as tools for the model

def _tool(name: str, description: str, required: tuple = (), /, **fields: Any) -> dict:
    return ai.function(name, description, {"type": "object", "properties": fields, "required": list(required)})


PROPOSE = _tool("propose_change", "Propose one change for approval. Lists must be the full new list.",
                ("patient_id", "tool", "title", "reason"), **(ai.CHANGE_FIELDS | {"patient_id": ai.TEXT}))
EVERYONE = [
    PROPOSE,
    _tool("show_waiting_approvals", "Show the changes that wait for a decision, with their buttons."),
    _tool("show_stop_button", "Show the emergency stop button for all AI agents."),
    _tool("open_screen", "Show a button that opens a screen. Use billing when someone wants to pay.", ("screen",),
          screen={"type": "string", "enum": list(SCREENS)}),
]
DOCTOR = [
    _tool("start_review", "Start the care team on one patient. Use it when a review or full check is asked for.",
          ("patient_id",), patient_id=ai.TEXT, goal=ai.TEXT),
    _tool("draft_note", "Draft a consultation note from the conversation in the person's message.", ("patient_id",),
          patient_id=ai.TEXT),
    _tool("run_attack_lab", "Run the security attacks on the running system."),
]


def offered(role: str) -> list[dict]:
    return EVERYONE + (DOCTOR if role == "doctor" else [])


def carry_out(c: Commands, name: str, a: dict) -> dict:
    pid = str(a.get("patient_id") or "").strip().upper()
    if name == "propose_change":
        return c.propose(a)
    if name == "start_review":
        return c.start_review(pid, str(a.get("goal") or ""))
    if name == "draft_note":
        return c.draft_note(pid)
    if name == "open_screen":
        return c.open_screen(str(a.get("screen") or ""))
    return {"show_waiting_approvals": c.show_waiting_approvals, "show_stop_button": c.show_stop_button,
            "run_attack_lab": c.run_attack_lab}[name]()
