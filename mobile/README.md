# MediLink for patients

A React Native (Expo) app for patients. It shows the patient their own record and, above all, **who touched it**:
every person and every AI agent that opened it, reviewed it, or proposed a change, and who approved what.

| Tab | What it does |
|---|---|
| Home | Name, doctor, next visit, bills, and how often staff and AI used the record in the last 30 days |
| My health | Allergies, conditions, medicines, test results (with what each test measures), doctor's notes |
| Visits | Booked visits, requests waiting for reception, and free times to ask for |
| Privacy | The "Let AI agents read my record" switch, and the full activity feed (filter: people, AI, you) |

## Run it

Start the backend from the project root first:

```bash
python -m scripts.dev --private-db --demo
```

Then, in this folder:

```bash
npm install
npx expo start --web        # opens in a browser at http://localhost:8081
```

Sign in with a demo patient's phone number, for example `9876500101` (Meera Nair). In demo mode the 6-digit code
is shown on screen. Without `--demo` it is only written to the backend's log, because there is no SMS service.

### On a phone

1. Start the backend with `--lan` so the phone can reach it.
2. Find your computer's address on the Wi-Fi (for example `192.168.1.20`).
3. Start the app with that address, then scan the QR code with Expo Go:

```powershell
$env:EXPO_PUBLIC_API_URL = "http://192.168.1.20:8000"; npx expo start
```

The Android emulator reaches the computer at `10.0.2.2`, which is the default there.

## Code

- `App.js`: sign-in state and the tab bar
- `src/api.js`: every backend call; the login token is kept in the phone's secure storage
- `src/screens/`: one file per tab, plus `SignIn.js`
- `src/ui.js`: colours (the same as the staff web app) and small shared components
