import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Printer } from "lucide-react";

import AppShell from "../components/AppShell";
import StatusBadge from "../components/StatusBadge";
import { get } from "../lib/api";

const PARTS = [
  ["alerts", "Alerts"], ["critical", "Dangers found by the care team"], ["waiting", "Waiting for a decision"],
  ["blocked", "Blocked by the safety gate"], ["done", "Done"], ["notes", "Notes"],
];

function Handover() {
  const navigate = useNavigate();
  const [hours, setHours] = useState(12);
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (localStorage.getItem("role") !== "doctor") {
      navigate("/");
      return;
    }
    get(`/handover?hours=${hours}`).then(setData).catch((e) => setError(e.message));
  }, [hours]);

  return (
    <AppShell>
      <section className="dashboard-hero">
        <div>
          <div className="eyebrow-row"><span className="eyebrow">SHIFT HANDOVER</span></div>
          <h1>Handover</h1>
          <p>What the next shift must know, most urgent patient first. Every line comes from the records.</p>
        </div>
        <div className="scribe-bar no-print">
          <select aria-label="Time period" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
            {[8, 12, 24, 72].map((h) => <option key={h} value={h}>Last {h} hours</option>)}
          </select>
          <button className="primary-button" onClick={() => window.print()}><Printer size={16} /> Print</button>
        </div>
      </section>

      {error && <div className="error-banner">{error}</div>}
      {data && !data.vitals_available && (
        <div className="error-banner">Bedside values are missing from this handover: {data.vitals_error}</div>
      )}
      {data?.patients.length === 0 && <section className="data-card"><p className="muted">Nothing to hand over in this period.</p></section>}

      {data?.patients.map((p) => (
        <section className="data-card handover" key={p.patient_id}>
          <h2>
            {p.name} <span>{p.patient_id}</span>
            {p.vitals && (
              <StatusBadge tone={p.vitals.stale ? "warning" : p.vitals.level === "high" ? "danger" : "warning"}>
                {p.vitals.stale ? `Last reading ${p.vitals.hours_ago} hours ago` : `NEWS2 ${p.vitals.score} (${p.vitals.level})`}
              </StatusBadge>
            )}
          </h2>
          {PARTS.filter(([key]) => p[key].length).map(([key, title]) => (
            <div key={key} className="handover-part">
              <strong>{title}</strong>
              <ul>{p[key].map((text, n) => <li key={n}>{text}</li>)}</ul>
            </div>
          ))}
        </section>
      ))}
      {data && <p className="muted">Made at {new Date(data.made_at).toLocaleString()} from records, alerts and decisions. Not written by a language model.</p>}
    </AppShell>
  );
}

export default Handover;
