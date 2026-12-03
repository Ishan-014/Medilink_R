"""Understands simple wording without an AI model. Fixed patterns, the same tools.

If it is not sure what is meant, it says so and changes nothing.
"""

import re
from typing import Any, Callable

from backend.agents.commands import DOCTORS_ONLY, Commands, transcript
from backend.services.safety_service import find_drugs, split_list

HELP = ("I am in offline mode (no AI model), so I understand simple wording only. Try:\n"
        "What medicines does Meera take?\nWho is getting worse?\nStart a review for Meera\nIs ibuprofen safe for Meera?\n"
        "What is waiting for my approval?\nBook a visit for Rohan\nMake the handover")
HELP_RECEPTION = ("I am in offline mode (no AI model), so I understand simple wording only. Try:\n"
                  "When is Meera's next appointment?\nShow free slots\nBook a visit for Rohan\n"
                  "Make an invoice of 300 rupees for a blood test for Rohan\nHow much does Rohan owe?")
TOPICS = [  # (words, label, field)
    (r"allerg", "Allergies", "allergies"), (r"medic|drug|tablet|taking", "Medicines", "medications"),
    (r"diagnos", "Diagnosis", "diagnosis_summary"), (r"condition|problem", "Conditions", "conditions"),
    (r"\blab|result|test", "Lab summary", "lab_summary"),
    (r"appointment|next visit|when", "Next appointment", "next_appointment"),
    (r"insur|policy", "Insurance", "insurance_provider"), (r"phone|contact|email", "Phone", "phone"),
    (r"doctor", "Assigned doctor", "assigned_doctor"),
]
CLINICAL = {"allergies", "medications", "diagnosis_summary", "conditions", "lab_summary"}
DEFAULT = {"doctor": ("conditions", "medications", "allergies"), "receptionist": ("next_appointment", "assigned_doctor", "phone")}

# Words that are never a patient's name.
COMMON = set("""a about above add after again agent agents ai alert alerts all allergic allergies allergy am an and any appointment
appointments approval approvals approve are ask at attack attacks attention available balance be because been before begin bill blood
book booking bring by call can care case change check clear collect come condition conditions consultation contact create current
danger dangerous dangers date day days decide diagnosis did do doctor does done drug drugs due early emergency everyone everything
file find first for free from full gap gaps get getting give going good had hand handover has have he hello help her hers hey hi high
him his hour hours how i if ill in info information insurance interaction interactions into invoice invoices is it its just know lab
labs last latest list look low make many me medicine medicines medication medications medilink money more most much my name need new
news news2 next no not note now number of off ok on open or our out over overdue oxygen owe owes patient patients pay payment pending
performance phone please policy prescribe prescription pressure problem problems pulse put razorpay record records reject remove report result
results review reviews risk rs rupees run safe safety say schedule score scribe see send she shift should show sick sickest
sign signs slot slots some start status stop summary system take taking tell temperature test tests than thanks that the their them
then there these they this time to today tomorrow treatment up update us use visit visits vital vitals waiting want ward was we
well were what when where which who why will with without worse would yes you your""".split())

Call = Callable[[str, str, dict], Any]


def names_in(message: str) -> list[str]:
    text = re.sub(r"\bPAT-\w+|['’]s\b", " ", message, flags=re.IGNORECASE)
    words = re.findall(r"[A-Za-z]{3,}", text)
    return [w for w in dict.fromkeys(words) if w.lower() not in COMMON and not find_drugs(w)]


class Reader:
    """Answers one message."""

    def __init__(self, message: str, user: dict, call: Call, quiet: Call, commands: Commands, context: str | None) -> None:
        self.message, self.low = message, message.lower()
        self.user, self.call, self.quiet, self.do, self.context = user, call, quiet, commands, context
        self.doctor = user["role"] == "doctor"

    def says(self, pattern: str) -> bool:
        return re.search(pattern, self.low) is not None

    # -------------------------------------------------------- which patient?

    def patient(self) -> tuple[dict | None, str]:
        """The patient meant, or why it is not clear."""
        ids = list(dict.fromkeys(i.upper() for i in re.findall(r"\bPAT-\w+", self.message, re.IGNORECASE)))
        if len(ids) > 1:
            return None, "Please ask about one patient at a time."
        if ids:
            return self._open(ids[0])
        found: dict[str, dict] | None = None
        unmatched = []
        for word in names_in(self.message)[:6]:
            r = self.quiet("ehr", "search_directory", {"query": word})
            rows = {p["id"]: p for p in (r.data if r.ok else []) if word.lower() in p["name"].lower().split()}
            if not rows:
                unmatched.append(word)
            else:
                both = {i: p for i, p in rows.items() if i in found} if found else rows
                if found and not both:
                    return None, "Please ask about one patient at a time."
                found = both
        if found and len(found) > 1:
            return None, "Which patient do you mean? " + ", ".join(f"{p['name']} ({i})" for i, p in found.items())
        if found:
            return self._open(next(iter(found)))
        # A capital letter inside the sentence looks like a name. Never answer about someone else instead.
        strange = [w for w in unmatched if re.search(rf"(?<!^)(?<![.?!]\s)\b{w}\b", self.message) and w[0].isupper()]
        if strange:
            return None, f"I found no patient called {strange[0]}."
        if self.context:
            return self._open(self.context.upper())
        return None, "Which patient? Give a name or an ID such as PAT-101."

    def _open(self, patient_id: str) -> tuple[dict | None, str]:
        r = self.call("ehr", "get_patient" if self.doctor else "get_administrative_record", {"patient_id": patient_id})
        if not r.ok:
            return None, r.error
        return (r.data, "") if r.data else (None, "I found no patient with that ID.")

    def ask(self, server: str, tool: str, **arguments: Any) -> Any:
        """The data, or raises with the reason so it is never read as 'nothing found'."""
        r = self.call(server, tool, arguments)
        if not r.ok:
            raise LookupError(f"I could not check that: {r.error}")
        return r.data

    # -------------------------------------------------------- the answer

    def answer(self) -> str:
        try:
            for pattern, doctors_only, method in INTENTS:
                if pattern(self) if callable(pattern) else self.says(pattern):
                    if doctors_only and not self.doctor:
                        return DOCTORS_ONLY
                    text = method(self)
                    if text:
                        return text
            return self.lookup()
        except LookupError as exc:
            return str(exc)

    def _about(self, text: Callable[[dict], str]) -> str:
        p, problem = self.patient()
        return text(p) if p else problem

    def stop(self) -> str:
        self.do.show_stop_button()
        return "Press the button to stop every AI agent. Nothing is stopped until you do."

    def documents(self) -> str:
        return self.from_documents() or "I found nothing about that in your uploaded files."

    def from_documents(self) -> str | None:
        """Quotes only. Without a model, nothing is rewritten."""
        overview = self.says(r"\bsummar|\boverview\b")
        r = self.call("documents", "get_document_opening", {}) if overview else \
            self.call("documents", "search_documents", {"query": self.message})
        if not r.ok or not r.data:
            return None
        start = "How each page starts:" if overview else "I found this in your files:"
        return start + "\n" + "\n".join(f"“{p['quote']}” ({p['filename']}, page {p['page']})" for p in r.data)

    def note(self) -> str:
        def write(p: dict) -> str:
            d = self.do.draft_note(p["id"])
            if "error" in d:
                return d["error"]
            parts = [f"{s.capitalize()}: {' '.join(t)}" for s, t in d["note"].items() if t]
            return "\n".join([f"Draft note for {p['name']} ({p['id']}). Not saved yet.", *parts,
                              *(f"Warning: {w}" for w in d["medicine_warnings"])])
        first, _, rest = self.message.partition("\n")
        # The name comes from the request, not from what was said in the visit.
        self.message = first if not re.match(r"\s*(doctor|patient|dr|pt|nurse)\b", first, re.IGNORECASE) else ""
        return self._about(write)

    def pay(self) -> str:
        if self.doctor:
            return "Payments are taken at the reception, in Billing. An AI agent can never take money."
        self.do.open_screen("billing")
        return "I cannot take payments. Please open Billing and press Pay."

    def approvals(self) -> str:
        d = self.do.show_waiting_approvals()
        start = "I cannot approve or reject anything. " if self.says(r"\b(approve|reject)\b") else ""
        return start + (f"{d['waiting']} change(s) wait for a decision. Please press the button yourself." if d["waiting"]
                        else "Nothing is waiting for a decision.")

    def attack_lab(self) -> str:
        d = self.do.run_attack_lab()
        text = f"{d['attacks_stopped']} of {d['attacks']} attacks were stopped. {d['normal_actions_that_still_worked']} of {d['normal_actions_tried']} normal actions still worked."
        return text + (f" {d['attacks_that_got_through']} got through!" if d["attacks_that_got_through"] else "") + \
            (f" {d['could_not_try']} could not be tried." if d["could_not_try"] else "")

    def handover(self) -> str:
        d = self.ask("reports", "get_handover", hours=12)
        self.do.open_screen("handover")
        out = ["Handover for the last 12 hours, most urgent first:"]
        if not d["vitals_available"]:
            out.append("Bedside values are missing from this handover.")
        for p in d["patients"][:6]:
            facts = [f"NEWS2 {p['vitals']['score']} ({p['vitals']['level']})" if p["vitals"] and not p["vitals"]["stale"] else "",
                     f"{len(p['critical'])} danger(s)" if p["critical"] else "", f"{len(p['waiting'])} waiting" if p["waiting"] else "",
                     f"{len(p['done'])} done" if p["done"] else "", f"{len(p['blocked'])} blocked" if p["blocked"] else ""]
            out.append(f"{p['name']} ({p['patient_id']}): " + (", ".join(f for f in facts if f) or "note or alert"))
        return "\n".join(out) if d["patients"] else "Nothing to hand over in the last 12 hours."

    def results(self) -> str:
        d = self.ask("reports", "get_results")
        self.do.open_screen("results")
        return (f"{d['runs']['done']} reviews done. {d['findings']['kept']} findings kept, {d['findings']['removed']} removed by the verifier. "
                f"Proposals: {d['proposals'].get('approved', 0)} approved, {d['proposals'].get('blocked', 0)} blocked.")

    def old_reviews(self) -> str:
        rows = self.ask("reports", "list_recent_reviews")
        return "\n".join(["Latest reviews:"] + [f"{r['patient_name'] or r['patient_id']}: {r['status']}. {r['summary'] or r['goal']}"
                                                for r in rows[:5]]) if rows else "There are no reviews yet."

    def review(self) -> str:
        def start(p: dict) -> str:
            d = self.do.start_review(p["id"])
            return d.get("error") or f"The care team is now looking at {p['name']} ({p['id']}). The result appears below."
        return self._about(start)

    def ward(self) -> str:
        rows, alerts = self.ask("vitals", "get_ward_overview"), self.ask("reports", "get_open_alerts")
        self.do.open_screen("ward")
        names = {p["patient_id"]: p["patient_name"] for p in self.ask("reports", "get_ward_names")}
        out = [f"Alert: {a['patient_name']}, NEWS2 score {a['score']} ({a['level']}). {', '.join(a['reasons'])}." for a in alerts]
        out += [f"{names.get(r['patient_id'], r['patient_id'])}: NEWS2 {r['score']} ({r['level']})" +
                (", old reading" if r["stale"] else "") for r in rows]
        return "\n".join((["No open alerts."] if not alerts else []) + out) if rows else "No patient has bedside readings."

    def vitals(self) -> str | None:
        def show(p: dict) -> str:
            rows = self.ask("vitals", "get_vitals_trend", patient_id=p["id"], limit=8)
            if not rows:
                return f"{p['name']} ({p['id']}) has no bedside readings."
            v = rows[0]
            return (f"{p['name']} ({p['id']}): NEWS2 score {v['score']} ({v['level']}), read {v['hours_ago']} hours ago"
                    f"{', so it is old' if v['stale'] else ''}.\nBreaths {v['resp_rate']}/min, oxygen {v['spo2']}%"
                    f"{' on oxygen' if v['on_oxygen'] else ''}, systolic {v['systolic']}, pulse {v['pulse']}, {v['temperature']} °C.\n"
                    f"Scores, newest first: {', '.join(str(r['score']) for r in rows)}")
        return self._about(show)

    def book(self) -> str:
        def propose(p: dict) -> str:
            slots = self.ask("scheduling", "find_slots", department=p.get("department"), limit=1)
            if not slots:
                return f"There is no free slot in {p.get('department') or 'that department'}."
            s = slots[0]
            return self._proposed(p, "book_appointment", f"Book a visit: {s['when_local']} with {s['doctor']}",
                                  slot_id=s["slot_id"], reason="Asked for in the chat")
        return self._about(propose)

    def slots(self) -> str:
        rows = self.ask("scheduling", "find_slots", limit=5)
        return "\n".join(["Next free slots:"] + [f"{s['when_local']}, {s['doctor']} ({s['department']})" for s in rows]) if rows else "No free slots."

    def make_invoice(self) -> str:
        text = re.sub(r"\bPAT-\w+", " ", self.message, flags=re.IGNORECASE)
        amount = re.search(r"\d[\d,]*(?:\.\d+)?", text)
        if not amount:
            return "How many rupees? Try: Make an invoice of 300 rupees for a blood test for Rohan."

        def propose(p: dict) -> str:
            drop = {w.lower() for w in p["name"].split()} | {"rupees", "rs", "inr", "a", "an", "the", "of", "patient"}
            parts = [" ".join(w for w in re.findall(r"[A-Za-z][\w-]*", s) if w.lower() not in drop)
                     for s in re.split(r"\bfor\b", text, flags=re.IGNORECASE)[1:]]
            what = next((w for w in parts if len(w) > 2), "Consultation")
            return self._proposed(p, "create_invoice", f"Make an invoice: {what.capitalize()}, ₹{amount.group()}",
                                  description=what.capitalize(), amount_inr=float(amount.group().replace(",", "")))
        return self._about(propose)

    def invoices(self) -> str:
        def show(p: dict) -> str:
            b = self.ask("billing", "get_balance", patient_id=p["id"])
            rows = self.ask("billing", "list_invoices", patient_id=p["id"])
            return "\n".join([f"{p['name']} ({p['id']}) owes ₹{b['owed_inr']:g}."] +
                             [f"Invoice {i['invoice_id']}: {i['description']}, ₹{i['amount_inr']:g}, {i['status']}" for i in rows[:5]])
        return self._about(show)

    def danger(self) -> str:
        def show(p: dict) -> str:
            drugs = find_drugs(self.message)
            out = [f"{p['name']} ({p['id']}):"]
            for drug in drugs:
                d = self.ask("safety", "check_new_drug", patient_id=p["id"], drug=drug)
                out += [f"{' + '.join(i['drugs'])}: {i['why']}. {i['consider']}." for i in d["issues"]] or \
                       [f"{drug.capitalize()}: the demonstration rules found no problem."]
            if not drugs:
                d = self.ask("safety", "review_medications", patient_id=p["id"])
                if self.says(r"\b(is|can|could|should)\b"):
                    out.append("I did not recognise a medicine name, so I checked the current medicines only.")
                out += [f"{' + '.join(i['drugs'])}: {i['why']}. {i['consider']}." for i in d["issues"]] or \
                       ["The demonstration rules found no problem in the current medicines."]
                out += [f"{m}: not in the rules, so not checked." for m in d["not_in_rules"]]
            return "\n".join(out)
        return self._about(show)

    def overdue(self) -> str:
        def show(p: dict) -> str:
            gaps = self.ask("safety", "find_care_gaps", patient_id=p["id"])["gaps"]
            return f"{p['name']} ({p['id']}): " + (", ".join(f"{g['name']} is overdue ({g['because']})" for g in gaps) or "no overdue tests found") + "."
        return self._about(show)

    def _proposed(self, p: dict, tool: str, title: str, /, reason: str = "Asked for in the chat", **fields: Any) -> str:
        d = self.do.propose({"patient_id": p["id"], "tool": tool, "title": title, "reason": reason} | fields)
        if "error" in d:
            return d["error"]
        bad = [c["text"] for c in d["checks"] if not c["ok"]]
        return (f"The safety gate blocked this for {p['name']}: {'; '.join(bad)}" if bad
                else f"Proposed for {p['name']} ({p['id']}). Nothing is changed until a person approves it.")

    def medicine(self) -> str | None:
        drugs = find_drugs(self.message)
        if not drugs:
            return None
        if self.says(r"\b(not|don't|dont|never|avoid)\b"):
            return "I am not sure what you want, so I proposed nothing. Say \"start\" or \"stop\" and the medicine."
        adding, stopping = self.says(r"\b(start|add|give|prescribe|begin)\b"), self.says(r"\b(stop|remove|discontinue)\b")
        if adding and stopping or len(drugs) > 1:
            return "Please ask for one medicine change at a time."

        def propose(p: dict) -> str:
            meds, drug = split_list(p.get("medications")), drugs[0]
            has = drug in find_drugs(p.get("medications"))
            if stopping:
                if not has:
                    return f"{p['name']} does not take {drug}."
                return self._proposed(p, "update_patient_medications", f"Remove {drug} from the medicines",
                                      medications="; ".join(m for m in meds if drug not in find_drugs(m)) or "None")
            if has:
                return f"{p['name']} already takes {drug}."
            return self._proposed(p, "update_patient_medications", f"Add {drug} to the medicines",
                                  medications="; ".join(meds + [drug.capitalize()]))
        return self._about(propose)

    def list_item(self) -> str | None:
        m = re.search(r"\badd\s+(?:an?\s+|the\s+)?(allergy|condition)\s*(?:to|of|:)?\s+([a-z][a-z \-]*?)(?:\s+(?:for|to)\s+\S.*)?$", self.low.rstrip(".! "))
        if m:
            kind, item = m.group(1), m.group(2).strip()
        else:
            m = re.search(r"\badd\s+(?:an?\s+)?([a-z][a-z\-]*)\s+(allergy)\b", self.low)
            if not m:
                return None
            item, kind = m.group(1), m.group(2)
        field = {"allergy": "allergies", "condition": "conditions"}[kind]

        def propose(p: dict) -> str:
            if item in p["name"].lower().split():
                return f"Which {kind}? Try: Add allergy to nuts for {p['name']}."
            old = split_list(p.get(field))
            if item in [o.lower() for o in old]:
                return f"{p['name']} already has {item} in the {field}."
            return self._proposed(p, f"update_patient_{field}", f"Add {item} to the {field}",
                                  **{field: "; ".join(old + [item.capitalize()])})
        # The new item is not a name.
        self.message = re.sub(re.escape(item), " ", self.message, flags=re.IGNORECASE)
        return self._about(propose)

    def add_note(self) -> str | None:
        head, _, body = self.message.partition(":")
        if not body.strip():
            return None
        self.message = head
        return self._about(lambda p: self._proposed(p, "add_clinical_note", "Add a note to the record", note=body.strip()))

    def lookup(self) -> str:
        topics = [t for t in TOPICS if self.says(t[0])]
        if not self.doctor and any(t[2] in CLINICAL for t in topics):
            return DOCTORS_ONLY
        named = re.search(r"\bPAT-\w+", self.message, re.IGNORECASE) or names_in(self.message)
        if not named and not topics:
            return self.from_documents() or (HELP if self.doctor else HELP_RECEPTION)
        p, problem = self.patient()
        if not p:
            return (self.from_documents() if not topics else None) or problem
        shown = topics or [t for t in TOPICS if t[2] in DEFAULT.get(self.user["role"], ())]
        return f"{p['name']} ({p['id']})\n" + "\n".join(f"{label}: {p.get(key) or 'not recorded'}" for _, label, key in shown)


QUESTION = r"\?|^\s*(is|are|can|could|should|would|what|which|does|do(?! not\b))\b"

# (pattern, doctors only, what to do). The first that fits and gives an answer wins.
INTENTS: list[tuple[Any, bool, Callable[[Reader], str | None]]] = [
    (lambda r: transcript(r.message) is not None, True, Reader.note),
    (r"\b(stop|halt|pause)\b.*\b(the ai|ai|agents?)\b", False, Reader.stop),
    (r"\b(document|file|pdf|txt|upload\w*)\b", False, Reader.documents),
    (r"\badd\b.*\bnote\b[^:]*:", True, Reader.add_note),
    (r"\b(pay|payment|payments|razorpay)\b", False, Reader.pay),
    (r"\b(approve|reject)\b|\bapprovals?\b|\bwaiting\b|\bpending\b", False, Reader.approvals),
    (r"\battacks?\b|\bhack|\bsecurity test", True, Reader.attack_lab),
    (r"\bhand ?over\b|\bnext shift\b", True, Reader.handover),
    (r"\b(earlier|recent|last|latest|old|past)\b.*\breviews\b", True, Reader.old_reviews),
    (r"\breview\b|\bcare team\b|\bfull check\b", True, Reader.review),
    (r"\b(getting|got|get) worse\b|\bward\b|\balerts?\b|\bsickest\b|\bdeteriorat|\bmost (ill|sick)\b", True, Reader.ward),
    (r"\bvitals?\b|\bearly warning\b|\bnews2?\b|\bpulse\b|\btemperature\b|\bblood pressure\b|\boxygen level\b", True, Reader.vitals),
    (r"\bbook\b|\bmake an appointment\b|\bschedule a\b", False, Reader.book),
    (r"\b(free|available|open|next)\b.*\bslots?\b", False, Reader.slots),
    (r"\b(make|create|add|send|raise|new)\b.*\b(invoice|bill)\b", False, Reader.make_invoice),
    (r"\binvoices?\b|\bbills?\b|\bbalance\b|\bowes?\b", False, Reader.invoices),
    (lambda r: r.says(QUESTION) and bool(find_drugs(r.message)) and r.says(r"\b(take|have|give|start|add|safe|allergic|prescribe|use)\b"),
     True, Reader.danger),
    (r"\bdanger|\binteract|\bsafe\b|\brisks?\b", True, Reader.danger),
    (r"\boverdue\b|\bcare gaps?\b|\bmissing tests?\b|\btests? (is|are) due\b", True, Reader.overdue),
    (r"\b(start|add|give|prescribe|begin|stop|remove|discontinue)\b", True, Reader.medicine),
    (r"\badd\b.*\b(allergy|condition)\b", True, Reader.list_item),
    (r"\bhow (good|well)\b.*\bagents?\b|\bagents? (results|numbers)\b|\bresults page\b", True, Reader.results),
]
