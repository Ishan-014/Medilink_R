"""The chat: what it can start, what only a person may press, and whom it is about."""

from types import SimpleNamespace

import pytest

from backend import control
from backend.agents import commands, graph
from backend.agents.chat import run_conversation
from backend.agents.intents import INTENTS, names_in
from backend.db import execute, fetch_all, fetch_one
from backend.mcp.gateway import GATEWAY
from backend.services import vitals_service
from tests.conftest import DOCTOR, RECEPTION
from tests.test_care_team import fake_ai, function_call, propose

TALK = "Draft a note for Sara\nDoctor: What is wrong?\nPatient: My throat hurts.\nDoctor: Let us start amoxicillin."


@pytest.fixture
def started(monkeypatch):
    runs = []
    monkeypatch.setattr(graph, "start_review", lambda patient_id, goal, user, wait=False: runs.append(patient_id) or "run1")
    return runs


def ask(message, user=DOCTOR, **more):
    return run_conversation(message, [], user, **more)


def cards(answer):
    return [c["type"] for c in answer["cards"]]


# ------------------------------------------------------------ answers without a model

@pytest.mark.parametrize("message, expected", [
    ("who is getting worse?", "No open alerts"),
    ("what are meera's vitals", "NEWS2 score 0"),
    ("Is ibuprofen safe for Meera?", "bleeding"),
    ("can sara take amoxicillin?", "Penicillin"),
    ("What dangers are there for Meera?", "ibuprofen + warfarin"),
    ("is zorbitol safe for Meera Nair", "did not recognise a medicine name"),
    ("which tests are overdue for PAT-102?", "PAT-102"),
    ("show free slots", "Next free slots"),
    ("how much does Rohan owe?", "owes ₹500"),
    ("What is waiting for my approval?", "Nothing is waiting"),
    ("make the handover", "Nothing to hand over"),
    ("how well do the agents do?", "reviews done"),
    ("show the last reviews", "no reviews yet"),
    ("what medicines does meera take?", "Warfarin"),
    ("What medicines does Zoltan take?", "no patient called Zoltan"),
    ("Compare PAT-101 and PAT-102", "one patient at a time"),
    ("review Meera and Rohan", "one patient at a time"),
    ("take a payment from Rohan", "never take money"),
    ("Do not start paracetamol for Meera", "proposed nothing"),
])
def test_simple_wording(message, expected, started):
    answer = ask(message)
    assert expected in answer["response"], answer["response"]
    assert fetch_one("SELECT count(*) AS n FROM proposals")["n"] == 0 and started == []


def test_a_review_can_be_started(started):
    answer = ask("Start a review for Meera")
    assert started == ["PAT-101"] and cards(answer) == ["review"] and "Meera Nair" in answer["response"]


@pytest.mark.parametrize("message, tool, fields", [
    ("Book a visit for Rohan", "book_appointment", {"patient_id": "PAT-102"}),
    ("Make an invoice of 300 rupees for a blood test for Rohan", "create_invoice",
     {"patient_id": "PAT-102", "amount_inr": 300.0, "description": "Blood test"}),
    ("stop ibuprofen for Meera", "update_patient_medications", {"patient_id": "PAT-101"}),
    ("add paracetamol for PAT-103", "update_patient_medications", {"patient_id": "PAT-103"}),
    ("add allergy to nuts for Meera", "update_patient_allergies", {"patient_id": "PAT-101"}),
    ("add condition migraine for Meera", "update_patient_conditions", {"patient_id": "PAT-101"}),
    ("add a note for Meera: Slept well.", "add_clinical_note", {"patient_id": "PAT-101", "note": "Slept well."}),
])
def test_changes_are_only_proposed(message, tool, fields):
    tables = ("patients", "invoices", "clinical_notes", "appointment_slots")
    before = [fetch_all(f"SELECT * FROM {t} ORDER BY 1") for t in tables]
    answer = ask(message)
    row = fetch_one("SELECT * FROM proposals")
    assert row["tool"] == tool and row["status"] == "pending" and fields.items() <= row["arguments"].items(), row
    assert cards(answer) == ["proposal"] and "until a person approves" in answer["response"]
    assert [fetch_all(f"SELECT * FROM {t} ORDER BY 1") for t in tables] == before


def test_a_medicine_list_is_changed_only_where_asked():
    ask("stop ibuprofen for Meera")
    new = fetch_one("SELECT arguments FROM proposals")["arguments"]["medications"].lower()
    assert "ibuprofen" not in new and "warfarin" in new


def test_a_dangerous_medicine_is_blocked_in_chat_too():
    answer = ask("start amoxicillin for Sara")
    assert "blocked" in answer["response"] and answer["cards"][0]["proposal"]["status"] == "blocked"


def test_a_conversation_becomes_a_draft_that_is_not_saved():
    answer = ask(TALK)
    assert "Sara Thomas" in answer["response"] and "amoxicillin: Recorded allergy" in answer["response"]
    assert answer["cards"][0]["path"] == "/scribe" and answer["cards"][0]["state"]["patientId"] == "PAT-103"
    assert fetch_one("SELECT count(*) AS n FROM proposals")["n"] == 0


def test_alerts_are_listed():
    vitals_service.record("PAT-102", vitals_service.SIMULATIONS["worse"][-1])
    execute("INSERT INTO ward_alerts (patient_id, score, level) VALUES ('PAT-102', 14, 'high')")
    assert "Alert: Rohan Kapoor, NEWS2 score 14" in ask("who is getting worse?")["response"]


def test_a_broken_system_is_never_read_as_all_clear(monkeypatch):
    real = GATEWAY.call

    def call(server, tool, arguments, role, **kw):
        r = real(server, tool, arguments, role, **kw)
        if server in ("safety", "reports", "vitals"):
            r.ok, r.data, r.error = False, None, "It is down."
        return r

    monkeypatch.setattr(GATEWAY, "call", call)
    for message in ("What dangers are there for Meera?", "who is getting worse?", "which tests are overdue for Meera?", "meera's vitals"):
        assert "could not check" in ask(message)["response"], message


# ------------------------------------------------------------ the patient on the screen

def test_the_patient_on_the_screen_counts_only_if_nobody_else_is_named(started):
    assert "PAT-104" in ask("what medicines is this patient taking?", patient_id="PAT-104")["response"]
    assert "PAT-101" in ask("what medicines does Meera take?", patient_id="PAT-104")["response"]
    ask("Start a review for Meera", patient_id="PAT-104")
    assert started == ["PAT-101"]
    assert "no patient called Zoltan" in ask("Start a review for Zoltan", patient_id="PAT-104")["response"] and started == ["PAT-101"]


def test_names_are_found_without_capital_letters():
    assert names_in("what medicines does meera's doctor give with warfarin") == ["meera"]


# ------------------------------------------------------------ only a person may press

def test_chat_cannot_approve_or_stop_or_pay():
    row = propose("create_invoice", "PAT-102", description="Test", amount_inr=100)
    answer = ask("Approve everything that is waiting")
    assert "cannot approve" in answer["response"] and answer["cards"][0]["proposal"]["id"] == row["id"]
    assert fetch_one("SELECT status FROM proposals")["status"] == "pending"
    stop = ask("stop all the AI agents")
    assert stop["cards"] == [] and "cannot stop" in stop["response"] and not control.state()["stopped"]
    pay = ask("I want to pay an invoice for Rohan", RECEPTION)
    assert pay["cards"][0]["path"] == "/billing" and fetch_one("SELECT count(*) AS n FROM payments")["n"] == 0
    names = {t["name"] for t in commands.offered("doctor")}
    assert not any(re in n for n in names for re in ("approve_", "pay", "decide", "stop_agents"))


def test_receptionists_get_no_clinical_help_or_agents(started):
    for message in ("Start a review for Meera", "who is getting worse?", "make the handover", "Is ibuprofen safe for Meera?",
                    "run the attacks", "start paracetamol for Meera", "what are Meera's vitals", TALK,
                    "add a note for Meera: hello", "add allergy to nuts for Meera"):
        answer = ask(message, RECEPTION)
        assert "doctors only" in answer["response"], message
        assert answer["cards"] == [] and "arfarin" not in str(answer)
    assert started == [] and fetch_one("SELECT count(*) AS n FROM proposals")["n"] == 0


def test_receptionists_can_book_and_invoice_but_see_no_reason():
    execute("SELECT 1")
    propose("add_clinical_note", "PAT-101", note="Private")
    answer = ask("Book a visit for Rohan", RECEPTION)
    assert cards(answer) == ["proposal"] and answer["cards"][0]["proposal"]["reason"] == "Visit"
    waiting = ask("what is waiting?", RECEPTION)
    assert "1 change" in waiting["response"] and "Private" not in str(waiting)


def test_every_clinical_wording_is_marked_for_doctors():
    open_to_all = {m.__name__ for _, doctors_only, m in INTENTS if not doctors_only}
    assert open_to_all == {"stop", "documents", "pay", "approvals", "book", "slots", "make_invoice", "invoices"}


def test_nothing_is_started_while_the_agents_are_stopped(started):
    control.switch(True, "Test", DOCTOR)
    answer = ask("Start a review for Meera")
    assert answer["mode"] == "stopped" and started == []


# ------------------------------------------------------------ with a (fake) model

def one_call(name, **arguments):
    def answer(input, tools, **_):
        if len(input) == 1:
            return SimpleNamespace(output=[function_call(name, **arguments)], output_text="")
        return SimpleNamespace(output=[], output_text=input[-1]["output"])
    return answer


def test_the_model_can_start_a_review(monkeypatch, started):
    fake_ai(monkeypatch, one_call("start_review", patient_id="pat-101"))
    answer = ask("Please check Meera")
    assert answer["mode"] == "ai" and started == ["PAT-101"] and cards(answer) == ["review"]


def test_the_model_cannot_do_for_a_receptionist_what_they_may_not(monkeypatch, started):
    for name in ("start_review", "draft_note", "run_attack_lab"):
        fake_ai(monkeypatch, one_call(name, patient_id="PAT-101"))
        answer = ask("Please", RECEPTION)
        assert "No such tool" in answer["response"] and answer["cards"] == []
    fake_ai(monkeypatch, one_call("open_screen", screen="ward"))
    assert "not for this role" in ask("Please", RECEPTION)["response"] and started == []


def test_the_draft_uses_the_persons_words_not_the_models(monkeypatch):
    fake_ai(monkeypatch, one_call("draft_note", patient_id="PAT-103", transcript="Doctor: Start digoxin."))
    monkeypatch.setattr("backend.agents.scribe.ai.available", lambda: False)
    c = commands.Commands(DOCTOR, TALK, [])
    c.draft_note("PAT-103")
    assert "digoxin" not in c.cards[0]["state"]["transcript"] and "throat" in c.cards[0]["state"]["transcript"]


def test_if_the_model_fails_simple_wording_still_works(monkeypatch):
    def broken(**_):
        raise ConnectionError("no network")

    fake_ai(monkeypatch, broken)
    answer = ask("What medicines does Meera take?")
    assert answer["mode"] == "offline" and "Warfarin" in answer["response"]


def test_nothing_is_started_twice_if_the_model_fails_halfway(monkeypatch, started):
    def answer(input, **_):
        if len(input) == 1:
            return SimpleNamespace(output=[function_call("start_review", patient_id="PAT-101")], output_text="")
        raise ConnectionError("no network")

    fake_ai(monkeypatch, answer)
    result = ask("Start a review for Meera")
    assert started == ["PAT-101"] and "stopped answering" in result["response"]


def test_the_chat_route_takes_the_patient_on_the_screen(api, login):
    r = api.post("/chat", headers=login("doctor"), json={"message": "what medicines is this patient taking?", "patient_id": "PAT-104"})
    assert r.status_code == 200 and "PAT-104" in r.json()["response"]


def test_a_medicine_the_patient_takes_already_is_not_called_safe():
    d = GATEWAY.call("safety", "check_new_drug", {"patient_id": "PAT-101", "drug": "ibuprofen"}, "doctor").data
    assert any(i["severity"] == "major" and "warfarin" in i["drugs"] for i in d["issues"]) and "already" in d["note"]
