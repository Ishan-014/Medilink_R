import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ClipboardCheck, ScrollText } from "lucide-react";

import AppShell from "../components/AppShell";
import ProposalCard from "../components/ProposalCard";
import StatusBadge from "../components/StatusBadge";
import { get } from "../lib/api";

const TABS = [["pending", "Waiting"], ["approved", "Approved"], ["blocked", "Blocked"], ["all", "All"]];

function describe(row) {
  const d = row.detail || {};
  return d.title || d.goal || d.tool || d.server || "";
}

function Approvals() {
  const navigate = useNavigate();
  const doctor = localStorage.getItem("role") === "doctor";
  const [tab, setTab] = useState("pending");
  const [proposals, setProposals] = useState([]);
  const [trail, setTrail] = useState([]);
  const [error, setError] = useState("");

  const load = async () => {
    try {
      setProposals(await get("/proposals"));
      if (doctor) setTrail(await get("/audit"));
    } catch (e) {
      setError(e.message);
    }
  };

  useEffect(() => {
    if (!localStorage.getItem("access_token")) {
      navigate("/");
      return;
    }
    load();
  }, []);

  const shown = proposals.filter((p) => tab === "all" || p.status === tab);

  return (
    <AppShell>
      <section className="dashboard-hero">
        <div>
          <div className="eyebrow-row">
            <span className="eyebrow">HUMAN CONTROL</span>
            <StatusBadge tone="success">{doctor ? "Doctor decides" : "Bookings only"}</StatusBadge>
          </div>
          <h1>Approvals</h1>
          <p>Agents can only propose. A change happens after a person approves it and the safety gate checks it again.</p>
        </div>
      </section>

      {error && <div className="error-banner">{error}</div>}

      <section className="data-card">
        <h2><ClipboardCheck size={17} /> Proposed changes</h2>
        <div className="tab-row" role="tablist">
          {TABS.map(([key, label]) => (
            <button key={key} role="tab" aria-selected={tab === key} className={tab === key ? "active" : ""} onClick={() => setTab(key)}>
              {label} <span>{proposals.filter((p) => key === "all" || p.status === key).length}</span>
            </button>
          ))}
        </div>
        {shown.length === 0 && <p className="muted">Nothing here.</p>}
        <div className="proposal-grid">
          {shown.map((p) => <ProposalCard key={p.id} proposal={p} onChange={load} showPatient />)}
        </div>
      </section>

      {doctor && (
        <section className="data-card">
          <h2><ScrollText size={17} /> Audit trail <span>last {trail.length}</span></h2>
          <div className="modern-table-wrapper">
            <table className="modern-table">
              <thead><tr><th>TIME</th><th>WHO</th><th>WHAT</th><th>PATIENT</th><th>DETAIL</th></tr></thead>
              <tbody>
                {trail.map((row) => (
                  <tr key={row.id}>
                    <td>{new Date(row.created_at).toLocaleString()}</td>
                    <td>{row.actor}</td>
                    <td><code>{row.action}</code></td>
                    <td>{row.patient_id || "—"}</td>
                    <td>{describe(row)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </AppShell>
  );
}

export default Approvals;
