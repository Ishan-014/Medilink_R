import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { AlertTriangle, CheckCircle2, FileText, Loader2, Mic, MicOff, Send, Sparkles } from "lucide-react";

import AppShell from "../components/AppShell";
import ProposalCard from "../components/ProposalCard";
import StatusBadge from "../components/StatusBadge";
import { get, post, upload } from "../lib/api";

const SECTIONS = [
  ["subjective", "Subjective", "What the patient says"], ["objective", "Objective", "What was measured"],
  ["assessment", "Assessment", "What the doctor thinks"], ["plan", "Plan", "What happens next"],
];
const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
const CAN_RECORD = typeof window.MediaRecorder !== "undefined" && !!navigator.mediaDevices?.getUserMedia;
const MAX_RECORDING_MS = 15 * 60 * 1000;
const BROWSER_ERRORS = {
  network: "The browser's speech service could not be reached. Use Chrome or Edge, or add an AI key so the server does it.",
  "not-allowed": "The browser did not allow the microphone. Allow it next to the address bar and try again.",
  "no-speech": "No speech was heard.",
  "audio-capture": "No microphone was found.",
};

function Scribe() {
  const navigate = useNavigate();
  const fromChat = useLocation().state;
  const [patients, setPatients] = useState([]);
  const [patientId, setPatientId] = useState(fromChat?.patientId || "PAT-103");
  const [transcript, setTranscript] = useState(fromChat?.transcript || "");
  const [draft, setDraft] = useState(null);
  const [note, setNote] = useState({});
  const [chosen, setChosen] = useState([]);
  const [marked, setMarked] = useState([]);
  const [sent, setSent] = useState([]);
  const [busy, setBusy] = useState("");
  const [listening, setListening] = useState(false);
  const [error, setError] = useState("");
  const [serverSpeech, setServerSpeech] = useState(false);
  const speech = useRef(null);
  const recorder = useRef(null);
  const leaving = useRef(false);

  useEffect(() => {
    if (localStorage.getItem("role") !== "doctor") {
      navigate("/");
      return undefined;
    }
    get("/doctor/patients").then((d) => setPatients(d.patients)).catch((e) => setError(e.message));
    get("/scribe/speech").then((d) => setServerSpeech(!!d.server)).catch(() => {});
    leaving.current = false;              // React may mount the page twice; only a real leave keeps it true
    return () => {
      leaving.current = true;
      speech.current?.abort();
      if (recorder.current?.state === "recording") recorder.current.stop();
    };
  }, []);

  const reset = () => {
    setDraft(null);
    setSent([]);
    setMarked([]);
  };

  const sample = async () => {
    const s = await get("/scribe/sample");
    setPatientId(s.patient_id);
    setTranscript(s.transcript);
    reset();
  };

  const listen = () => {
    if (listening) {
      speech.current?.stop();
      if (recorder.current?.state === "recording") recorder.current.stop();
      return;
    }
    setError("");
    if (serverSpeech && CAN_RECORD) record();
    else browserListen();
  };

  // Speech to text on the server: the page records the sound and the backend's AI model writes it down.
  // This works in any browser.
  const record = async () => {
    let input;
    try {
      input = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (e) {
      setError(e.name === "NotAllowedError" ? BROWSER_ERRORS["not-allowed"] : BROWSER_ERRORS["audio-capture"]);
      return;
    }
    const type = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"]
      .find((t) => MediaRecorder.isTypeSupported(t));
    const r = new MediaRecorder(input, type ? { mimeType: type } : undefined);
    const forPatient = patientId;
    const parts = [];
    const limit = setTimeout(() => r.state === "recording" && r.stop(), MAX_RECORDING_MS);
    r.ondataavailable = (e) => e.data.size && parts.push(e.data);
    r.onstop = async () => {
      clearTimeout(limit);
      input.getTracks().forEach((t) => t.stop());
      setListening(false);
      if (leaving.current) return;
      const form = new FormData();
      form.append("patient_id", forPatient);
      form.append("audio", new Blob(parts, { type: (r.mimeType || type || "audio/webm").split(";")[0] }), "consultation");
      setBusy("hear");
      try {
        const { text } = await upload("/scribe/transcribe", form);
        if (text) setTranscript((t) => [t.trim(), text].filter(Boolean).join("\n"));
        else setError(BROWSER_ERRORS["no-speech"]);
      } catch (e) {
        setError(e.message);
      } finally {
        setBusy("");
      }
    };
    r.start();
    recorder.current = r;
    setListening(true);
  };

  // Speech to text by the browser itself (Chrome and Edge), when the backend has no AI key.
  const browserListen = () => {
    const s = new Speech();
    s.continuous = true;
    s.lang = "en-IN";
    s.onresult = (event) => {
      const text = Array.from(event.results).slice(event.resultIndex).filter((r) => r.isFinal).map((r) => r[0].transcript.trim());
      if (text.length) setTranscript((t) => [t.trim(), ...text].filter(Boolean).join("\n"));
    };
    s.onerror = (event) => setError(BROWSER_ERRORS[event.error] || `The microphone did not work (${event.error}).`);
    s.onend = () => setListening(false);
    s.start();
    speech.current = s;
    setListening(true);
  };

  const write = async () => {
    setBusy("draft");
    setError("");
    reset();
    try {
      const d = await post("/scribe/draft", { patient_id: patientId, transcript });
      setDraft(d);
      setNote(Object.fromEntries(SECTIONS.map(([key]) => [key, d.note[key].map((e) => ({ ...e }))])));
      setChosen(d.medicines.filter((m) => m.checked && !m.issues.some((i) => i.severity === "major")).map((m) => m.drug));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  };

  const submit = async () => {
    setBusy("submit");
    setError("");
    try {
      const text = Object.fromEntries(SECTIONS.map(([key]) => [key, note[key].map((e) => e.text)]));
      setSent(await post("/scribe/submit", { patient_id: patientId, note: text, medicines: chosen }));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  };

  const edit = (key, n, text) => setNote({ ...note, [key]: note[key].map((e, i) => (i === n ? { ...e, text } : e)) });
  const toggle = (drug) => setChosen(chosen.includes(drug) ? chosen.filter((d) => d !== drug) : [...chosen, drug]);

  return (
    <AppShell>
      <section className="dashboard-hero">
        <div>
          <div className="eyebrow-row">
            <span className="eyebrow">CONSULTATION SCRIBE</span>
            <StatusBadge tone="success">Every line has a source</StatusBadge>
          </div>
          <h1>Scribe</h1>
          <p>Turns a consultation into a draft note. You edit it, and it is saved only after approval.</p>
        </div>
      </section>

      {error && <div className="error-banner">{error}</div>}

      <div className="review-columns">
        <section className="data-card">
          <h2><FileText size={17} /> Conversation</h2>
          <div className="scribe-bar">
            <select aria-label="Patient" value={patientId} onChange={(e) => { setPatientId(e.target.value); reset(); }}>
              {patients.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.id})</option>)}
            </select>
            <button className="secondary-button compact-button" onClick={sample}>Use the example</button>
            {((serverSpeech && CAN_RECORD) || Speech) && (
              <button className="secondary-button compact-button" onClick={listen} disabled={busy === "hear"}
                title={serverSpeech && CAN_RECORD
                  ? "Records the conversation. When you press Stop, the AI model writes it down."
                  : "Your browser turns speech into text. Some browsers send the sound to their maker to do this."}>
                {busy === "hear" ? <Loader2 size={15} className="spin" /> : listening ? <MicOff size={15} /> : <Mic size={15} />}
                {" "}{busy === "hear" ? "Writing it down…" : listening ? "Stop" : "Speak"}
              </button>
            )}
          </div>
          {draft ? (
            <>
              <ol className="transcript">
                {draft.lines.map((l) => (
                  <li key={l.n} className={marked.includes(l.n) ? "marked" : ""}><b>{l.who === "unknown" ? "" : `${l.who}: `}</b>{l.text}</li>
                ))}
              </ol>
              <button className="secondary-button compact-button" onClick={reset}>Edit the conversation</button>
            </>
          ) : (
            <>
              <textarea className="scribe-text" value={transcript} onChange={(e) => setTranscript(e.target.value)} maxLength={20000}
                aria-label="Conversation" placeholder={"Doctor: What brings you in today?\nPatient: I have had a fever since Monday."} />
              <button className="primary-button" disabled={busy === "draft" || transcript.trim().length < 10} onClick={write}>
                {busy === "draft" ? <Loader2 size={16} className="spin" /> : <Sparkles size={16} />} Write the note
              </button>
            </>
          )}
        </section>

        <section className="data-card">
          <h2>Draft note {draft && <span>{draft.mode === "ai" ? "AI model" : "Offline rules (no AI key)"}</span>}</h2>
          {!draft && <p className="muted">The note appears here. Point at a line to see where it comes from.</p>}
          {draft && SECTIONS.map(([key, title, help]) => (
            <div className="soap" key={key}>
              <h3>{title} <span>{help}</span></h3>
              {note[key].length === 0 && <p className="muted">Nothing was said.</p>}
              {note[key].map((entry, n) => (
                <textarea key={n} rows={Math.ceil(entry.text.length / 62) || 1} value={entry.text} aria-label={`${title} ${n + 1}`}
                  onChange={(e) => edit(key, n, e.target.value)} onFocus={() => setMarked(entry.lines)}
                  onMouseEnter={() => setMarked(entry.lines)} onMouseLeave={() => setMarked([])} />
              ))}
            </div>
          ))}
          {draft?.removed.map((r, n) => (
            <p className="muted" key={n}><AlertTriangle size={13} /> Removed: “{r.text}”. {r.why}</p>
          ))}
          {draft?.medicines.length > 0 && (
            <div className="soap">
              <h3>Medicines in the plan <span>checked against the record</span></h3>
              {draft.medicines.map((m) => {
                const danger = m.issues.filter((i) => i.severity === "major");
                return (
                  <label className={`scribe-drug ${danger.length || !m.checked ? "bad" : ""}`} key={m.drug}>
                    <input type="checkbox" checked={chosen.includes(m.drug)} onChange={() => toggle(m.drug)} />
                    {danger.length || !m.checked ? <AlertTriangle size={15} /> : <CheckCircle2 size={15} />}
                    <span><strong>{m.drug}</strong> {!m.checked ? `Not checked: ${m.error}` : m.issues.length ? m.issues.map((i) => `${i.why}.`).join(" ") : "No problem found by the rules."}</span>
                  </label>
                );
              })}
            </div>
          )}
          {draft && sent.length === 0 && (
            <button className="primary-button" disabled={busy === "submit"} onClick={submit}>
              <Send size={16} /> Send for approval
            </button>
          )}
          {sent.map((p) => (
            <ProposalCard key={p.id} proposal={p} onChange={(q) => setSent((list) => list.map((x) => (x.id === q.id ? q : x)))} />
          ))}
        </section>
      </div>
    </AppShell>
  );
}

export default Scribe;
