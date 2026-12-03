import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Activity, BellRing, CheckCheck, Eye, HeartPulse, Network, TrendingDown, TrendingUp } from "lucide-react";

import AppShell from "../components/AppShell";
import StatusBadge from "../components/StatusBadge";
import { get, post } from "../lib/api";

const TONE = { low: "success", medium: "warning", high: "danger" };
const WORD = { low: "Low risk", medium: "Medium risk", high: "High risk" };
const time = (t) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

const WIDTH = 260;
const HEIGHT = 74;
const MAX = 20; // the highest possible NEWS2 score

/** The score over time. The dashed lines are where the score becomes medium (5) and high (7). */
function ScoreChart({ history, name }) {
  const [at, setAt] = useState(null);
  const x = (n) => 24 + (n * (WIDTH - 32)) / Math.max(1, history.length - 1);
  const y = (score) => HEIGHT - 6 - (score * (HEIGHT - 12)) / MAX;
  const last = history.length - 1;
  const shown = at ?? last;
  const move = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    const n = Math.round((((event.clientX - box.left) / box.width) * WIDTH - 24) / ((WIDTH - 32) / Math.max(1, last)));
    setAt(Math.max(0, Math.min(last, n)));
  };
  if (last < 0) return null;
  return (
    <div className="score-chart">
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" onMouseMove={move} onMouseLeave={() => setAt(null)}
        aria-label={`NEWS2 scores of ${name}, oldest first: ${history.map((h) => h.score).join(", ")}`}>
        {[5, 7].map((level) => (
          <g key={level}>
            <line x1="24" x2={WIDTH - 8} y1={y(level)} y2={y(level)} className="limit" />
            <text x="18" y={y(level) + 3} textAnchor="end">{level}</text>
          </g>
        ))}
        <polyline points={history.map((h, n) => `${x(n)},${y(h.score)}`).join(" ")} />
        <circle cx={x(shown)} cy={y(history[shown].score)} r="4.5" />
      </svg>
      <span>Score {history[shown].score} at {time(history[shown].taken_at)}</span>
    </div>
  );
}

function Ward() {
  const navigate = useNavigate();
  const [ward, setWard] = useState(null);
  const [error, setError] = useState("");

  const load = () => get("/ward").then((w) => { setWard(w); setError(""); }).catch((e) => setError(e.message));

  useEffect(() => {
    if (localStorage.getItem("role") !== "doctor") {
      navigate("/");
      return undefined;
    }
    load();
    const timer = setInterval(load, 2000);
    return () => clearInterval(timer);
  }, []);

  const send = async (path, body) => {
    try {
      await post(path, body);
      await load();
    } catch (e) {
      setError(e.message);
    }
  };

  const sentinel = ward?.sentinel;
  const watching = sentinel?.running && sentinel.ok;

  return (
    <AppShell>
      <section className="dashboard-hero">
        <div>
          <div className="eyebrow-row">
            <span className="eyebrow">EARLY WARNING</span>
            <StatusBadge tone={!ward ? "neutral" : watching ? "success" : "danger"}>
              {!ward ? "Loading" : watching ? `Sentinel is watching ${sentinel.watching} patients`
                : sentinel.ok === null && sentinel.running ? "Sentinel is starting" : "Sentinel cannot see the ward"}
            </StatusBadge>
          </div>
          <h1>Ward</h1>
          <p>The Ward Sentinel reads the bedside values every few seconds. When a patient gets worse, it raises an alert and starts the care team by itself.</p>
        </div>
      </section>

      {error && <div className="error-banner">{error}</div>}
      {ward && !watching && sentinel.ok === false && (
        <div className="error-banner">The ward is not being watched right now. {sentinel.error} Check the patients yourself.</div>
      )}

      {ward?.alerts.length > 0 && (
        <section className="data-card">
          <h2><BellRing size={17} /> Alerts <span>{ward.alerts.filter((a) => a.status === "open").length} open</span></h2>
          <div className="alert-list">
            {ward.alerts.map((a) => (
              <div key={a.id} className={`ward-alert ${a.level}`}>
                <div>
                  <strong>{a.patient_name}: NEWS2 score {a.score} ({WORD[a.level].toLowerCase()})</strong>
                  <p>{a.reasons.join(", ")}. {a.status === "acknowledged" && `Seen by ${a.handled_by}.`}</p>
                </div>
                {!a.run_id && <span className="muted">The review waits until the AI agents are started again.</span>}
                {a.run_id && (
                  <button className="secondary-button compact-button" onClick={() => navigate(`/care-team?run=${a.run_id}`)}>
                    <Network size={15} /> Care team review
                  </button>
                )}
                {a.status === "open" && (
                  <button className="primary-button compact-button" onClick={() => send(`/ward/alerts/${a.id}/acknowledge`)}>
                    <CheckCheck size={15} /> I have seen it
                  </button>
                )}
              </div>
            ))}
          </div>
        </section>
      )}

      <div className="ward-grid">
        {ward?.patients.map((p) => (
          <section key={p.patient_id} className={`data-card ward-card ${p.stale ? "stale" : p.level}`}>
            <div className="ward-head">
              <div>
                <strong>{p.name}</strong>
                <span>{p.patient_id}</span>
              </div>
              <div className="ward-score">
                <b>{p.score}</b>
                <StatusBadge tone={p.stale ? "warning" : TONE[p.level]}>{p.stale ? "Old reading" : WORD[p.level]}</StatusBadge>
              </div>
            </div>
            <ScoreChart history={p.history} name={p.name} />
            <dl className="ward-values">
              <div><dt>Breaths</dt><dd>{p.resp_rate}/min</dd></div>
              <div><dt>Oxygen</dt><dd>{p.spo2}%{p.on_oxygen && " on O₂"}</dd></div>
              <div><dt>Systolic</dt><dd>{p.systolic}</dd></div>
              <div><dt>Pulse</dt><dd>{p.pulse}</dd></div>
              <div><dt>Temp</dt><dd>{p.temperature}°C</dd></div>
              <div><dt>Alert</dt><dd>{p.consciousness === "A" ? "Yes" : `No (${p.consciousness})`}</dd></div>
            </dl>
            <p className="muted">{p.reasons.length ? `Points from: ${p.reasons.join(", ")}` : "All values are normal."} · read at {time(p.taken_at)}</p>
            <div className="ward-actions">
              <button className="secondary-button compact-button" onClick={() => navigate(`/doctor/patient/${p.patient_id}`)}>
                <Eye size={15} /> Open
              </button>
              {ward.demo && (
                <>
                  <button className="secondary-button compact-button demo" onClick={() => send("/ward/simulate", { patient_id: p.patient_id, what: "worse" })}>
                    <TrendingUp size={15} /> Demo: get worse
                  </button>
                  <button className="secondary-button compact-button demo" onClick={() => send("/ward/simulate", { patient_id: p.patient_id, what: "better" })}>
                    <TrendingDown size={15} /> Demo: recover
                  </button>
                </>
              )}
            </div>
          </section>
        ))}
      </div>

      {ward && ward.patients.length === 0 && !ward.error && (
        <section className="data-card"><p className="muted"><HeartPulse size={15} /> No patient has bedside readings.</p></section>
      )}
      <p className="muted"><Activity size={13} /> NEWS2 is a UK early warning score (0 to 20). 5 means urgent review, 7 means emergency. A single very abnormal value also needs urgent review.
        {ward?.demo && " The demo buttons play made-up readings."}</p>
    </AppShell>
  );
}

export default Ward;
