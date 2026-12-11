import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { CheckCircle2, Circle, Phone, PhoneOff, Volume2, VolumeX } from "lucide-react";

import AppShell from "../components/AppShell";
import StatusBadge from "../components/StatusBadge";
import { get, post } from "../lib/api";
import "../phone.css";

const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"];

function Step({ done, children }) {
  return (
    <li className={done ? "done" : ""}>
      {done ? <CheckCircle2 size={16} /> : <Circle size={16} />}
      <span>{children}</span>
    </li>
  );
}

function PhoneLine() {
  const navigate = useNavigate();
  const [setup, setSetup] = useState(null);
  const [error, setError] = useState("");
  const [caller, setCaller] = useState("9876500101");
  const [call, setCall] = useState(null);           // { id, digits (keys expected), end }
  const [lines, setLines] = useState([]);           // { who: "line" | "caller", text }
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [speak, setSpeak] = useState(false);
  const log = useRef(null);

  useEffect(() => {
    if (!localStorage.getItem("access_token")) {
      navigate("/");
      return;
    }
    get("/ivr/setup").then(setSetup).catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight, behavior: "smooth" });
  }, [lines]);

  function hear(said) {
    setLines((l) => [...l, ...said.map((text) => ({ who: "line", text }))]);
    if (speak && window.speechSynthesis) {
      const u = new SpeechSynthesisUtterance(said.join(" "));
      u.lang = "en-IN";
      window.speechSynthesis.speak(u);
    }
  }

  async function turn(digits, id = call?.id) {
    setBusy(true);
    setError("");
    try {
      const r = await post("/ivr/simulate", { call_id: id, caller, digits });
      hear(r.say);
      if (r.dial) setLines((l) => [...l, { who: "note", text: `The call is put through to ${r.dial}.` }]);
      setCall({ id: r.call_id, digits: r.digits, end: r.end });
      if (r.end) setLines((l) => [...l, { who: "note", text: "The line hung up." }]);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  function start() {
    window.speechSynthesis?.cancel();
    setLines([{ who: "note", text: `Calling from ${caller || "a hidden number"}…` }]);
    setTyped("");
    turn(null, null);
  }

  function hangUp() {
    window.speechSynthesis?.cancel();
    setCall(null);
    setLines((l) => [...l, { who: "note", text: "You hung up." }]);
  }

  function press(key) {
    if (!call || call.end || busy) return;
    if (key === "#") {
      send(typed);
      return;
    }
    if (key === "*") return;
    const next = typed + key;
    if (call.digits && next.length >= call.digits) send(next);
    else setTyped(next);
  }

  function send(keys) {
    window.speechSynthesis?.cancel();
    setLines((l) => [...l, { who: "caller", text: keys ? `Pressed ${keys.split("").join(" ")}` : "Pressed nothing" }]);
    setTyped("");
    turn(keys || null);
  }

  const live = call && !call.end;

  return (
    <AppShell>
      <section className="dashboard-hero">
        <div>
          <div className="eyebrow-row"><span className="eyebrow">PHONE LINE</span></div>
          <h1>Phone line (IVR)</h1>
          <p>
            For patients without a smartphone. They call one number and use the keypad to hear their visits, bills and
            medicines, ask for a visit, hear who used their record, and turn AI access on or off.
          </p>
        </div>
      </section>

      {error && <div className="error-banner">{error}</div>}

      <div className="phone-layout">
        <section className="data-card phone-card">
          <div className="phone-head">
            <h2>Try a call</h2>
            <button className="icon-button" title={speak ? "Stop reading aloud" : "Read aloud"} onClick={() => setSpeak(!speak)}>
              {speak ? <Volume2 size={18} /> : <VolumeX size={18} />}
            </button>
          </div>
          {setup && !setup.simulator ? (
            <p className="muted">The simulator only works when the backend runs with <code>--demo</code>.</p>
          ) : (
            <>
              <div className="phone-caller">
                <label htmlFor="caller">Calling from</label>
                <input id="caller" value={caller} onChange={(e) => setCaller(e.target.value)} disabled={live} />
                {!live ? (
                  <button className="primary-button" onClick={start} disabled={busy}><Phone size={16} /> Call</button>
                ) : (
                  <button className="danger-button" onClick={hangUp}><PhoneOff size={16} /> Hang up</button>
                )}
              </div>
              <p className="muted small">
                Demo: Meera Nair calls from 9876500101 and hears her menu at once. Change the number to try an
                unknown caller.
              </p>

              <div className="phone-log" ref={log}>
                {lines.length === 0 && <p className="muted">Press Call to ring the MediLink phone line.</p>}
                {lines.map((l, n) => <div key={n} className={`phone-line ${l.who}`}>{l.text}</div>)}
              </div>

              <div className="phone-typed">
                {live && call.digits ? (
                  <span>{typed ? typed.split("").join(" ") : "…"} <em>({call.digits === 1 ? "1 key" : `${call.digits} keys, or # to finish`})</em></span>
                ) : <span className="muted">{live ? "Listening…" : " "}</span>}
              </div>

              <div className="keypad">
                {KEYS.map((k) => (
                  <button key={k} onClick={() => press(k)} disabled={!live || busy || k === "*"}>{k}</button>
                ))}
              </div>
              <button className="secondary-button wide" onClick={() => send("")} disabled={!live || busy}>
                Stay silent (no key pressed)
              </button>
            </>
          )}
        </section>

        <section className="data-card">
          <div className="phone-head">
            <h2>Twilio</h2>
            {setup && (setup.ready ? <StatusBadge tone="success">Connected</StatusBadge>
              : <StatusBadge tone="warning">Not set up yet</StatusBadge>)}
          </div>
          {setup && (
            <>
              <ol className="setup-steps">
                <Step done={setup.has_account_sid && setup.has_auth_token}>
                  Put <code>TWILIO_ACCOUNT_SID</code> and <code>TWILIO_AUTH_TOKEN</code> from the Twilio console in <code>.env</code>.
                </Step>
                <Step done={!!setup.phone_number}>
                  Buy or pick a voice number and put it in <code>TWILIO_PHONE_NUMBER</code>
                  {setup.phone_number ? ` (${setup.phone_number})` : ""}.
                </Step>
                <Step done={!!setup.public_url}>
                  Make the backend reachable from the internet, for example <code>ngrok http 127.0.0.1:8000</code>, and put that
                  https address in <code>TWILIO_PUBLIC_URL</code>.
                </Step>
                <Step done={setup.ready}>
                  In the Twilio console, set the number's "A call comes in" webhook to
                  {setup.webhook ? <> <code>{setup.webhook}</code></> : <> <code>&lt;TWILIO_PUBLIC_URL&gt;/ivr/voice</code></>}, method POST.
                </Step>
                <Step done={setup.reception_number}>
                  Optional: <code>IVR_RECEPTION_NUMBER</code>, so "press 0" reaches the reception desk.
                </Step>
              </ol>
              <p className="muted small">Restart the backend after changing <code>.env</code>. Voice: {setup.voice}, {setup.language}.</p>
              <h3>How callers are checked</h3>
              <ul className="plain-list">
                <li>The calling number is matched to a patient's phone number, and the caller goes straight to the menu. Nothing is typed.</li>
                <li>A number the hospital does not have is put through to reception if a number is set, and otherwise the call ends.</li>
                <li>Every call shows in the patient's app, so a call they did not make can be noticed.</li>
                <li>Every request from Twilio must carry Twilio's signature, made with your auth token.</li>
                <li>A visit asked for by phone waits on Approvals, like one from the app.</li>
              </ul>
            </>
          )}
        </section>
      </div>
    </AppShell>
  );
}

export default PhoneLine;
