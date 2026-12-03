import { useState } from "react";
import { Ban, Check, CheckCircle2, ShieldCheck, X, XCircle } from "lucide-react";

import StatusBadge from "./StatusBadge";
import { post } from "../lib/api";

const LABELS = {
  pending: ["Waiting for you", "warning"],
  approved: ["Approved and done", "success"],
  rejected: ["Rejected", "neutral"],
  blocked: ["Blocked by safety gate", "danger"],
  stale: ["Out of date", "warning"],
  failed: ["Failed", "danger"],
};

const FIELDS = {
  update_patient_medications: "medications",
  update_patient_allergies: "allergies",
  update_patient_conditions: "conditions",
};

const items = (text) => (text || "").split(/[;,]/).map((i) => i.trim()).filter(Boolean);

/** Shows a list change as removed (red) and added (green) items. */
function Diff({ before, after }) {
  const old = items(before);
  const next = items(after);
  const has = (list, item) => list.some((i) => i.toLowerCase() === item.toLowerCase());
  return (
    <div className="diff">
      {old.map((i) => <span key={`o${i}`} className={has(next, i) ? "" : "removed"}>{i}</span>)}
      {next.filter((i) => !has(old, i)).map((i) => <span key={`n${i}`} className="added">+ {i}</span>)}
    </div>
  );
}

function ProposalCard({ proposal, onChange, showPatient = false }) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [label, tone] = LABELS[proposal.status] || [proposal.status, "neutral"];
  const field = FIELDS[proposal.tool];

  const decide = async (approve) => {
    setBusy(true);
    setError("");
    try {
      onChange(await post(`/proposals/${proposal.id}/decide`, { approve, note }));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <article className={`proposal ${proposal.status}`}>
      <div className="proposal-top">
        <div>
          {showPatient && <span className="tiny-label">{proposal.patient_name || proposal.patient_id}</span>}
          <h3>{proposal.title}</h3>
          <p>{proposal.reason}</p>
        </div>
        <StatusBadge tone={tone}>{label}</StatusBadge>
      </div>

      {field && <Diff before={proposal.before} after={proposal.arguments?.[field]} />}
      {proposal.arguments?.note && <blockquote>{proposal.arguments.note}</blockquote>}

      <ul className="gate-checks">
        {(proposal.gate?.checks || []).map((c) => (
          <li key={c.name} className={c.ok ? "ok" : "bad"}>
            {c.ok ? <CheckCircle2 size={14} /> : <Ban size={14} />}
            <strong>{c.name}</strong> {c.text}
          </li>
        ))}
      </ul>

      {proposal.status === "pending" && (
        <div className="proposal-actions">
          <input aria-label="Note for the record" placeholder="Note (optional)" value={note} maxLength={500}
            onChange={(e) => setNote(e.target.value)} />
          <button className="secondary-button compact-button" disabled={busy} onClick={() => decide(false)}>
            <X size={15} /> Reject
          </button>
          <button className="primary-button compact-button" disabled={busy} onClick={() => decide(true)}>
            <Check size={15} /> Approve
          </button>
        </div>
      )}

      {proposal.decided_by && (
        <div className="proposal-foot">
          <ShieldCheck size={13} /> {proposal.decided_by}
          {proposal.decision_note && ` · "${proposal.decision_note}"`}
          {proposal.result?.error && ` · ${proposal.result.error}`}
        </div>
      )}
      {error && <div className="proposal-foot bad"><XCircle size={13} /> {error}</div>}
    </article>
  );
}

export default ProposalCard;
