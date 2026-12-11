# MediLink: what is new, in two phases

The stack stays the same: React + Vite, FastAPI, PostgreSQL, an AI model, LangGraph, MCP.

## Where the project started

One chatbot answered questions about one patient table. It had real limits:

| Problem | Why it matters |
|---|---|
| The AI called Python functions directly | MCP existed, but nothing used it |
| One agent did everything | Nothing checked its work |
| The AI could change a record by itself | No doctor approved the change |
| Receptionists could reach clinical data | The chat and one endpoint ignored roles |
| You could not see what the AI did | No record of its steps |
| The frontend did not compile | Stray text in `Chatbot.jsx` |

## Phase 1: a care team you can watch and control (done)

Idea: **agents investigate, rules check them, the doctor decides.**

1. **Real MCP.** Three MCP servers (records, safety, scheduling), each its own process.
   A gateway finds their tools at run time and restarts a server that stops.
2. **A team of agents** (LangGraph). A coordinator picks the specialists. Records, Safety,
   Care Gaps and Scheduling work at the same time. A Verifier checks their findings.
   A Summarizer writes the result.
3. **A safety gate.** Fixed rules, not the AI, check every proposed change. The gate can
   block the AI. It also blocks a change if the record has changed since it was proposed.
4. **Doctor approval.** Agents can only *propose* changes. A doctor approves or rejects.
5. **Audit trail.** Every agent step, tool call and decision is saved.
6. **Privacy by role.** The gateway gives receptionists administrative tools only.
7. **Live screens.** Care Team (watch the agents), Approvals, and MCP Explorer.
8. **Works without an AI key.** A clearly labelled offline planner uses the same tools.
9. **Foundation.** Database setup script, requirements, tests, and the fixes above.

## Phase 2: agents that act before being asked (done)

1. **Ward Sentinel.** Watches vital signs, scores them (NEWS2) and starts a case review
   by itself when a patient gets worse.
2. **Consultation Scribe.** Turns a visit conversation into a draft SOAP note, which then
   goes through the same approval.
3. **Document answers with sources.** Uploaded PDFs are searched and quoted by page.
   Each person can search only their own files.
4. **Shift handover.** One-page summary of what changed and what is waiting.
5. **Results page.** Numbers from real use, and a fixed test with known answers.
6. **Billing with Razorpay (test mode).** An approved booking makes an invoice. A person pays it in
   Razorpay's window. Agents can propose an invoice but have no way to take money.

## Extra: proof and control (done)

1. **Attack Lab.** Runs 20 attacks on the running system: an AI that misbehaves or makes things up, a trick
   hidden in a patient's words, and people who attack the login, files, database or payments. An attack counts
   as stopped only if it fails for the expected reason. Seven honest actions must still work.
2. **Emergency stop.** Ends running reviews at their next step, blocks new proposals, approvals and writes.
   Ward alerts keep working, because they are fixed rules and not AI. A restart does not undo it.
3. **Chat that can act.** The chat starts reviews, shows alerts and waiting approvals, drafts notes, makes the
   handover, runs the Attack Lab and proposes changes. It cannot approve, take money or stop the AI: for those
   it shows a button. Simple wording also works without an AI key.
4. **Login fix.** The app no longer uses a login secret that anyone can read in the code.

## Not a goal

This is a student/portfolio prototype with made-up patients. The safety rules are a small
demonstration set, not a complete medical database.

## Phase 3: the patient app (done)

Idea: **the patient can see what happened to their record, and say no to AI.**

1. **Patient app** in `mobile/` (React Native, Expo). Signs in with a one-time code. A patient login only opens
   `/patient/...` endpoints, and those read the patient ID from the signed login, never from the request.
2. **Who touched my record.** Opening a record (staff screen, AI chat or MCP Explorer) is written to the audit trail.
   The app shows the patient's part of it in plain sentences: staff by name and role, AI reviews, AI proposals and
   who decided them, ward alerts, bills.
3. **AI switch.** When the patient turns AI off, reviews, the AI chat and the Scribe refuse that record. The Ward
   Sentinel still raises the alert, and starts the review only if AI is turned on again.
4. **Ask for a visit.** The request is a proposal like any other: reception approves it and the safety gate checks
   the slot again.
5. **Attack Lab** gains two attacks (a patient login on staff screens, guessing a sign-in code) and one honest action.

## Phase 4: the phone line (done)

Idea: **a basic phone gets the same rights as the app.**

1. **IVR over Twilio.** One number, keypad only. The caller is matched by their number, or types it, and must type
   their date of birth. Three wrong answers end the call and the patient is told in the app. Two failed calls in an
   hour pause phone sign-in.
2. **Same rules as the app.** Next visit, ask for a visit (approved by reception), bills, who used the record, AI
   access on or off, medicines and allergies, and "press 0" for reception.
3. **Twilio signature** on every request. No auth token, no phone line.
4. **Simulator** in the staff app (demo mode), so the call can be shown without Twilio or a phone.

