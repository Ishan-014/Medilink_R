# Demo script (about 20 minutes)

## Start

Three terminals in the project folder:

```powershell
.venv\Scripts\python -m scripts.dev --private-db --demo
```

```powershell
npm --prefix frontend run dev
```

```powershell
npm --prefix mobile run web
```

- Staff app: http://localhost:5173. Click **Doctor**, then **Demo sign-in**.
- Patient app: http://localhost:8081. Narrow the browser window, or open it on a phone (see `mobile/README.md`).

For a real phone call, also run a fourth terminal (see "Phone line (IVR)" in the README):

```powershell
ngrok http 127.0.0.1:8000
```

Put the `https://` address it shows in `TWILIO_PUBLIC_URL` in `.env`, restart the backend,
and set `<that address>/ivr/voice` (HTTP POST) as the voice webhook on your Twilio number.
On the free ngrok plan the address changes each time ngrok starts.

Start the backend again shortly before you show it. That gives the ward fresh readings.
Restart it too after any change to `.env`.

To start again with clean data: stop the backend, delete the `.devdb` folder, start it again.

## Show: the care team (staff app, doctor)

1. **What was wrong before (30 s).** One chatbot, and it could change records by itself.
   The AI did not really use MCP. Receptionists could reach clinical data.

2. **Ward (90 s).** On **Meera Nair** press "Demo: get worse". Wait about 12 seconds.
   The score climbs, an alert appears, and the Sentinel starts the care team *by itself*.
   Press "Care team review".

3. **Care Team (60 s).** Five agents worked at the same time. They found the high score and
   warfarin + ibuprofen (bleeding risk). Click a finding to see its evidence.

4. **Approve (30 s).** Approve "Remove ibuprofen". Say: *agents propose, the doctor decides.*

5. **Scribe (90 s).** "Use the example", then "Write the note". Point at a line: its source lights up.
   Amoxicillin is red, because Sara is allergic to penicillin. Tick it anyway and send:
   the safety gate blocks it. The note waits for approval.

6. **Document answers (45 s).** MediLink AI: upload a PDF, ask about it. The answer names the file and page.

7. **Handover (20 s).** One page for the next shift, sickest patient first.

8. **Results (30 s).** Press "Run the test": 39 cases with known answers.

9. **MCP Explorer (45 s).** Seven servers, 38 tools. Try `create_invoice`: refused, because it needs approval.
   There is no payment tool at all: an agent can never take money.

10. **Attack Lab (60 s).** Press "Start the attacks". 20 attacks on the live system, each one stopped.
    Say what stopped it: gateway, safety gate, verifier or login. The seven honest actions still work.

11. **MediLink AI chat (90 s).** Type these one at a time:
    - "Start a review for Meera": the review runs inside the chat (about 50 seconds with the AI model).
    - "Is ibuprofen safe for Meera?": it warns about bleeding with warfarin.
    - "Start amoxicillin for Sara": blocked, because Sara is allergic to penicillin.
    - "What is waiting for my approval?": cards appear. You press Approve, not the AI.

## Show: the patient's side

12. **Patient app sign-in (45 s).** In the patient app type `9876500101` (Meera Nair) and press
    "Send me a code". In demo mode the code is shown on screen; tap it, then sign in.
    Say: *no password, a 6-digit code that lasts 5 minutes and allows 5 tries.*

13. **Who used my record (60 s).** **Home** counts staff views, AI reviews and AI proposals.
    **Privacy** lists each one in plain words: the doctor who opened her record a minute ago,
    the care team review, the ibuprofen proposal and who approved it. Staff show by name and role, never by e-mail.

14. **Turn AI off (60 s).** In **Privacy**, switch AI access off. In the staff app chat type
    "Start a review for Meera": refused, because Meera said no. Her feed shows that she changed it.
    Switch it back on.

15. **Ask for a visit (60 s).** **Visits**: pick a free time and send the request.
    It is only a request: nothing is booked yet.

## Show: reception

16. **Receptionist (90 s).** Sign out of the staff app, sign in as **Receptionist**. No clinical pages.
    **Approvals**: Meera's visit request is waiting. Approve it: the visit is booked
    and an invoice is made. In the patient app, **Visits** now shows the visit and the bill.
    Open **Billing** and press **Pay**.
    - With Razorpay test keys: Razorpay's own window opens. Choose Netbanking, any bank, then "Success".
    - Without keys: a window marked SIMULATED opens.

## Show: the phone line

17. **Phone line (2 min).** For patients without a smartphone. Either call your Twilio number,
    or open **Phone line** in the staff app and use the simulator (it needs no Twilio).
    - The line greets Meera and reads the menu at once. Nothing is typed. In the simulator the caller is
      Meera's number; a real call from your own phone is answered as Meera because `.env` has
      `IVR_DEMO_PATIENT=PAT-101`.
    - Press **1**: her next visit (the one just booked).
    - Press **4**: who used her record recently, read aloud.
    - Press **2**, then **1**: she asks for a visit. It waits on **Approvals**, like the app's request.
    In the patient app, **Privacy** shows the call. Say: *the same rules, over any phone.*

## Questions you may get

- **Is it real AI?** With an AI key the agents use the model. Without one, a fixed
  planner runs and the screen says "Offline planner". The tools, verifier and gate are the same.
- **What if the AI makes something up?** The verifier removes any finding whose medicine,
  number, date or patient is not in the tool results.
- **What if the safety system is down?** Medicine changes are blocked and the summary says
  "Not checked. Do not read this as safe."
- **What if the Sentinel cannot see the ward?** The Ward page says so in red. Silence is never shown as "all well".
- **Is the payment real?** No. Only Razorpay *test* keys are accepted. Live keys are refused.
- **Can someone fake a payment?** The amount comes from our database. The server checks Razorpay's
  signature and then asks Razorpay itself. No patient data is sent to Razorpay.
- **Can a patient see other patients, or staff screens?** No. A patient's sign-in works only on the
  patient app's own endpoints, and only for that patient. The Attack Lab tries both.
- **Can someone call pretending to be the patient?** The line trusts the number the call comes from, and
  caller ID can be faked. That is fine for a demo, not for real patients: a real line would add a PIN.
  What limits it: every call shows in the patient's app, and nothing in the medical record changes by phone.
  A visit asked for by phone still waits for reception to approve it.
- **Can someone fake a call from Twilio?** No. Every request must carry Twilio's signature, made with our auth token.
- **Why MCP?** Any MCP client can use these servers: `python -m backend.mcp.server safety`.
- **39 of 39, is that not too good?** We wrote the cases. It shows the code does what we meant,
  not how it would do in a real hospital.
- **So nobody can hack it?** We cannot say that. We chose these 20 attacks. Others may exist.
- **Is it safe for real patients?** No. The rules are a small demonstration set.
