# MediLink

MediLink is a role-based healthcare operations and AI assistant prototype built for a hospital workflow demo. The project combines a React frontend, a FastAPI backend, PostgreSQL-backed EHR data, and an AI + LangGraph-powered clinical assistant. The goal is to simulate a realistic clinic environment where doctors and receptionists can review patient records and ask context-aware questions through an AI interface.

This project is intended for academic, demo, and portfolio use. It uses synthetic healthcare data and is not designed for real-world clinical deployment.

## Demo overview

MediLink includes:
- a three-step staff authentication flow: credentials → ID card QR → facial recognition
- doctor and receptionist role-based dashboards
- patient search, listing, and detail views
- encrypted JWT-based session management
- AI-powered patient queries using an AI model, LangGraph, and MCP-style tool execution
- PDF/TXT upload
- PostgreSQL-backed patient records and role-specific access control

## Why this project exists

The project demonstrates how a healthcare system can integrate:
- operational workflows for staff,
- data access rules based on roles,
- an AI assistant grounded in real patient records,
- and a practical interface for clinical ask-and-answer workflows.

It is designed as a working prototype showing how medical record access, structured EHR data, and LLM-based reasoning can be combined in a single system.

---

## What is new

Agents investigate, fixed rules check them, and a person decides. See [docs/PLAN.md](docs/PLAN.md) and
[docs/DEMO.md](docs/DEMO.md).

- **Care Team**: several agents study one patient at the same time. You watch every step.
- **Real MCP**: records, safety, scheduling, vital signs, documents, billing and reports are seven separate MCP servers (38 tools).
- **Chat that can act**: start a review, see alerts, draft a note, make the handover, run the Attack Lab or propose a
  change, all by typing. Approving, paying and stopping the AI stay buttons that a person presses.
- **Ward Sentinel**: watches vital signs (NEWS2 score), raises alerts and starts a review by itself.
- **Consultation Scribe**: a conversation becomes a draft note. Each line shows its source.
- **Document answers** that quote the file and page.
- **Billing with Razorpay (test mode)**, **shift handover** and a **results page**.
- **Attack Lab**: 20 real attacks on the running system, and 7 honest actions that must still work.
- **Emergency stop**: anyone on the staff can stop every AI agent at once. Only a doctor can start them again.
- **Verifier**: removes any finding its evidence does not support, and adds dangers the agents missed.
- **Safety gate**: fixed rules that can block a change the AI wants. If a check cannot run, the answer is no.
- **Approvals**: agents can only propose. A person approves, and the gate checks again.
- **Audit trail**, **MCP Explorer**, and privacy by role.
- **Works without an AI key**: a fixed planner runs instead, and the screen says so.
- **Patient app** (`mobile/`, React Native + Expo): patients see who opened their record and what the AI did with it,
  can turn AI access off, read their own record in plain words, and ask for a visit. See [Patient app](#patient-app).
- **Phone line (IVR, Twilio)** for patients with a basic phone: the keypad gives the same things as the app.
  A simulator in the staff app works without Twilio. See [Phone line](#phone-line-ivr).

## Architecture

```text
React (Vite)
    |
FastAPI  -- login, roles, live review stream, approvals, audit
    |
LangGraph care team
    coordinator -> records | vitals | safety | care gaps | scheduling   (at the same time)
                -> verifier -> planner -> safety gate -> summarizer
    |
MCP gateway  -- checks role, refuses unapproved writes, restarts stopped servers
    |       |          |           |         |           |
   ehr   safety   scheduling   vitals   documents   billing      (MCP servers, one process each)
    |       |          |           |         |           |
                        PostgreSQL

Ward Sentinel  -- reads "vitals" every 4 seconds and starts the care team
Razorpay (test mode)  -- paid by a person in the browser, checked by FastAPI. Never by an agent.
```

## Main features

### 1. Staff authentication
- Credential login
- QR-based ID card validation
- Face verification step
- Final JWT access token for app sessions

### 2. Role-based access control
- Doctor access for clinical data
- Receptionist access for operational data
- Protected endpoints enforced on the backend

### 3. Patient management
- Patient list and search
- Patient detail view
- Real PostgreSQL EHR data access
- Synthetic records for demo purposes

### 4. AI assistant
- Natural-language patient queries
- Tool-based routing for patient-specific questions
- PostgreSQL-grounded answers
- Context-aware chat for clinical and admin use cases

### 5. Document support
- PDF/TXT upload. The chat searches your own files and names the file and page. Scanned PDFs are not read.

---

## Patient app

A React Native (Expo) app in [`mobile/`](mobile/) for patients. It is built around **transparency**:

- **Privacy tab**: a feed of everyone who opened the record (staff by name and role, never e-mail), every AI care
  team review, every change the AI proposed and who approved or rejected it. It is read from the same audit trail
  the staff see.
- **AI switch**: "Let AI agents read my record". When off, care team reviews (by a doctor or the Ward Sentinel), the
  AI chat and the Scribe refuse to read that record. Doctors still open it themselves and ward alerts still work.
- **My health**: allergies, conditions, medicines, and test results with what each test measures.
- **Visits**: free times in the patient's department. A request waits on the staff Approvals screen and goes
  through the same safety gate as an AI proposal. An approved visit makes a bill, shown on the Home tab.

Sign-in is a 6-digit code for the phone number or e-mail the hospital has. There is no SMS service: the code is
written to the backend log, and with `--demo` it is also shown in the app. Codes last 5 minutes, work once and
lock after 5 wrong tries. A patient login cannot open any staff endpoint.

```bash
python -m scripts.dev --private-db --demo     # backend (add --lan to reach it from a phone)
cd mobile
npm install
npx expo start --web                           # or scan the QR code with Expo Go
```

On a phone, set `EXPO_PUBLIC_API_URL=http://<your computer's IP>:8000` before `npx expo start`, and start the
backend with `--lan`. Demo patients: 9876500101 (Meera Nair), 9876500102 (Rohan Kapoor), 9876500001 (Aarav Sharma).

---

## Phone line (IVR)

For patients without a smartphone. They call one Twilio number and use the keypad:

| Key | What happens |
|---|---|
| 1 | Hear the next visit, and how many requests wait for reception |
| 2 | Hear 3 free times and press 1 to 3 to ask for one (reception approves it, as with the app) |
| 3 | Hear unpaid bills |
| 4 | Hear the last 3 times someone, or an AI agent, used the record |
| 5 | Allow or stop AI access to the record |
| 6 | Hear medicines and allergies |
| 0 | Be put through to reception (only if `IVR_RECEPTION_NUMBER` is set) |
| 9 | Hear the menu again |

**Who is calling?** The number the call comes from is matched to a patient's phone number (the last 10 digits),
and the caller goes straight to the menu: nothing has to be typed. A number the hospital does not have is put
through to reception if `IVR_RECEPTION_NUMBER` is set; otherwise the line says it does not recognise the number and
ends the call. Every call shows in the patient's app ("You called the MediLink phone line"), so a call they did not
make can be noticed. Caller ID can be faked, so this suits a demo, not real patients.

**Calling from your own phone in a demo.** Set `IVR_DEMO_PATIENT=PAT-101` (demo mode only). A call from any number
the hospital does not have is then answered as Meera Nair, so the line works from any phone. Her app shows it as
"A demo call from another number". Leave it empty to turn this off.

**Security.** Every request to `POST /ivr/voice` must carry Twilio's `X-Twilio-Signature`, made with your auth token.
Without `TWILIO_AUTH_TOKEN` the line is off.

### Try it without Twilio

Run the backend with `--demo`, sign in to the staff app, and open **Phone line**. Press **Call**, then use the keypad.
Meera Nair calls from 9876500101, so the call goes straight to her menu. The page can read the answers aloud.
To call from your own phone through Twilio, set `IVR_DEMO_PATIENT` (see above).

### Connect Twilio

1. In the [Twilio console](https://console.twilio.com), copy the Account SID and Auth Token, and buy or pick a
   number with voice.
2. Make the backend reachable over https, for example `ngrok http 8000`.
3. Fill in `.env` and restart the backend:

   ```env
   TWILIO_ACCOUNT_SID=AC...
   TWILIO_AUTH_TOKEN=...
   TWILIO_PHONE_NUMBER=+1...
   TWILIO_PUBLIC_URL=https://your-tunnel.ngrok-free.app
   IVR_RECEPTION_NUMBER=+91...        # optional, for "press 0"
   IVR_DEMO_PATIENT=PAT-101           # optional, demo only: answer any unknown number as Meera
   ```

4. In the Twilio console, open the number. Under **Voice**, set "A call comes in" to **Webhook**,
   `https://your-tunnel.ngrok-free.app/ivr/voice`, **HTTP POST**.
5. Call the number. The staff app's **Phone line** page shows which steps are done.

A Twilio trial account can only call and be called by verified numbers, and plays a short trial message first.

---

## Tech stack

### Frontend
- React
- Vite
- React Router
- Lucide React icons

### Backend
- Python
- FastAPI
- Uvicorn
- PostgreSQL + psycopg2
- PyJWT
- pwdlib
- python-multipart
- pypdf

### AI / orchestration
- AI model (API key needed)
- LangGraph
- MCP servers and client (official Python SDK)

---

## Project structure

```text
backend/
  agents/     care team graph, AI and offline planners, verifier, approvals, chat
  mcp/        seven MCP servers and the gateway
  services/   patient record, safety rules, scheduling, vital signs, documents, billing, reports
  routers/    API for reviews, approvals, audit, MCP, ward, scribe and billing
  auth/       three-step login
  main.py     the app
db/           schema.sql, phase2.sql, phase3.sql, phase4.sql
frontend/src/ pages, components, lib/api.js
mobile/       patient app (Expo): App.js, src/screens, src/api.js
scripts/      init_db.py, dev.py, provision_staff.py
tests/
docs/         PLAN.md, DEMO.md
```

---

## Roles and access

### Doctor role
Doctors can access clinical patient information such as:
- patient conditions
- medications
- allergies
- lab summaries
- diagnosis summary
- patient overview
- doctor-facing AI assistance

### Receptionist role
Receptionists can access administrative information such as:
- patient listings
- contact information
- appointment and schedule details
- department / assignment data
- non-clinical operational context

---

## Demo accounts

The app seeds demo users for local testing.

### Doctor
- Email: doctor@medilink.demo
- Password: doctor123

### Receptionist
- Email: reception@medilink.demo
- Password: reception123

---

## Database setup

Copy `.env.example` to `.env`, fill in your PostgreSQL details, then:

```bash
python -m scripts.init_db
```

It adds missing tables and made-up patients. It never changes rows that already exist.

---

## Environment variables

Create a `.env` file in the project root with values like:

```env
MEDILINK_DB_NAME=medilink
MEDILINK_DB_HOST=localhost
MEDILINK_DB_PORT=5432
MEDILINK_DB_USER=postgres
MEDILINK_DB_PASSWORD=root

MEDILINK_JWT_SECRET=change-this-to-a-random-secret
MEDILINK_CARD_SECRET=change-this-to-a-random-card-secret

AI_API_KEY=your_key
AI_MODEL=gpt-5-mini

RAZORPAY_KEY_ID=rzp_test_...
RAZORPAY_KEY_SECRET=...
```

> Important: never commit your real `.env` values. The included `.gitignore` protects them.

---

## Razorpay (test mode)

1. Make a free account at https://dashboard.razorpay.com and switch it to **Test mode**.
2. Account & Settings, API Keys, "Generate Test Key".
3. Put both values in `.env` as `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET`. Start the backend again.
4. Sign in as Receptionist, open **Billing**, press **Pay**.
   Choose Netbanking, any bank, then "Success" on Razorpay's test page.

Only keys that start with `rzp_test_` work. Live keys are refused. Without keys, `--demo` offers simulated
payments that are clearly marked. `RAZORPAY_WEBHOOK_SECRET` is optional: it lets Razorpay call
`POST /billing/webhook`, which needs a public address.

---

### Login secret

Put your own random value in `MEDILINK_JWT_SECRET`. If it is missing, or still the example value, the app makes a
random one at each start, so people must sign in again after a restart.

---

## Backend setup

```bash
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m scripts.dev
```

- No PostgreSQL? Add `--private-db`. It makes its own database in `.devdb`.
- No ID card or camera? Add `--demo`. It also allows made-up bedside readings and simulated payments. Do not use it outside a demo.
- For the face step of login, also install `requirements-face.txt` (large).

---

## Frontend setup

From the frontend folder:

```bash
cd frontend
npm install
npm run dev
```

The frontend runs at:

```text
http://localhost:5173
```

---

## Core endpoints

### Authentication
- `POST /auth/login/credentials`
- `POST /auth/login/id-card`
- `POST /auth/login/face`
- `GET /me`

### Doctor endpoints
- `GET /doctor/patients`
- `GET /doctor/patient/{patient_id}`

### Receptionist endpoints
- `GET /receptionist/patients`
- `GET /receptionist/patient/{patient_id}`

### AI chat endpoints
- `POST /chat`
- `POST /chat/upload`

### Care team
- `POST /agents/runs`, `GET /agents/runs/{id}`, `GET /agents/runs/{id}/stream`
- `GET /proposals`, `POST /proposals/{id}/decide`
- `GET /audit`, `GET /mcp/servers`, `POST /mcp/call`

### Safety controls
- `GET /agents/control`, `POST /agents/control/stop`, `POST /agents/control/start`, `POST /lab/run`

### Ward, scribe, reports
- `GET /ward`, `POST /ward/alerts/{id}/acknowledge`
- `POST /scribe/draft`, `POST /scribe/submit`
- `GET /handover`, `GET /results`, `POST /results/benchmark`

### Patient app
- `POST /patient/login/start`, `POST /patient/login/verify`
- `GET /patient/me`, `GET /patient/health`, `GET /patient/bills`
- `GET /patient/appointments`, `GET /patient/slots`, `POST /patient/appointments`
- `GET /patient/activity`, `GET /patient/privacy`, `PUT /patient/privacy`

### Phone line
- `POST /ivr/voice` (called by Twilio, checked by its signature)
- `GET /ivr/setup`, `POST /ivr/simulate` (staff; the simulator needs `--demo`)

### Billing (receptionist)
- `GET /billing`, `POST /billing/invoices`, `POST /billing/invoices/{id}/pay`, `POST /billing/verify`
- `POST /billing/webhook` (called by Razorpay, checked by its signature)

---

## AI assistant behavior

The chatbot is not a generic response bot. It is built to reason over real EHR data and only call tools when the prompt is relevant to patient information.

Examples of valid AI queries:

```text
Find information on Aarav.
What is the diagnosis of PAT-001?
Show me allergies for Aarav Sharma.
Summarize this patient record.
```

The model uses patient tools grounded in PostgreSQL records. Plain greetings such as “hello there” remain conversational; patient-specific questions trigger real lookup behavior.

---

## Testing

```bash
.venv\Scripts\python -m pytest -q
```

The tests start their own PostgreSQL and the real MCP servers. They never call the AI model or Razorpay.

---

## Important notes

- This is a demo project using synthetic patient records.
- The login flow uses a QR code and facial recognition as a prototype authentication chain.
- The medicine rules are a small demonstration set, not a medical database. Unknown medicines are never called safe.
- The app is built for demonstration and learning, not clinical deployment.

---

## License

This project is intended for educational and demonstration use.

## Credits

MediLink combines:
- FastAPI backend
- React + Vite frontend
- PostgreSQL EHR data
- AI model integration
- LangGraph orchestration
- Multi-layer staff authentication
