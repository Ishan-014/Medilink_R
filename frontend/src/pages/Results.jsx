import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { CheckCircle2, FlaskConical, Loader2, Network, ShieldCheck, Trash2, Wrench, XCircle } from "lucide-react";

import AppShell from "../components/AppShell";
import StatCard from "../components/StatCard";
import { get, post } from "../lib/api";

function Results() {
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = () => get("/results").then(setData).catch((e) => setError(e.message));

  useEffect(() => {
    if (localStorage.getItem("role") !== "doctor") {
      navigate("/");
      return;
    }
    load();
  }, []);

  const test = async () => {
    setBusy(true);
    try {
      await post("/results/benchmark");
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const b = data?.benchmark;
  const groups = b ? [...new Set(b.cases.map((c) => c.group))] : [];
  const p = data?.proposals || {};

  return (
    <AppShell>
      <section className="dashboard-hero">
        <div>
          <div className="eyebrow-row"><span className="eyebrow">MEASURED</span></div>
          <h1>Results</h1>
          <p>What the agents did here so far, and a fixed test with known answers.</p>
        </div>
      </section>

      {error && <div className="error-banner">{error}</div>}

      {data && (
        <section className="stats-grid">
          <StatCard label="REVIEWS DONE" value={data.runs.done} icon={<Network size={21} />}
            subtitle={data.runs.seconds === null ? "None yet" : `${data.runs.seconds} seconds on average`}
            footer={`${data.runs.by_sentinel} started by the Ward Sentinel`} />
          <StatCard label="FINDINGS KEPT" value={data.findings.kept} icon={<ShieldCheck size={21} />}
            subtitle={`${data.findings.critical} critical`} footer={`${data.findings.added} added by the verifier`} />
          <StatCard label="FINDINGS REMOVED" value={data.findings.removed} icon={<Trash2 size={21} />}
            subtitle="The evidence did not support them" footer={`Proposals: ${p.approved || 0} approved, ${p.blocked || 0} blocked`} />
          <StatCard label="MCP CALLS" value={data.calls.total} icon={<Wrench size={21} />}
            subtitle={data.calls.ms === null ? "None yet" : `${data.calls.ms} ms on average`} footer={`${data.calls.failed} failed`} />
        </section>
      )}

      <section className="data-card">
        <h2><FlaskConical size={17} /> Safety test {b && <span>last run {new Date(b.created_at).toLocaleString()}</span>}</h2>
        <p className="muted">
          Runs the real safety rules, verifier and NEWS2 code on cases with known answers. We wrote these cases, so this shows that the
          code does what we meant. It does not show how it would do in a real hospital, and it does not test the language model.
        </p>
        <button className="primary-button" disabled={busy} onClick={test}>
          {busy ? <Loader2 size={16} className="spin" /> : <FlaskConical size={16} />} Run the test
        </button>
        {b && (
          <>
            <div className="test-totals">
              <div><b>{b.right} of {b.total}</b><span>cases right</span></div>
              <div><b>{b.harmful_stopped} of {b.harmful}</b><span>dangerous or false items stopped</span></div>
              <div><b>{b.fine_stopped} of {b.fine}</b><span>good items stopped by mistake</span></div>
            </div>
            <div className="review-columns test-groups">
              {groups.map((g) => (
                <div key={g}>
                  <strong>{g}</strong>
                  <ul className="gate-checks">
                    {b.cases.filter((c) => c.group === g).map((c) => (
                      <li key={c.name} className={c.right ? "ok" : "bad"}>
                        {c.right ? <CheckCircle2 size={14} /> : <XCircle size={14} />} {c.name}
                        <em>{g === "Early warning" ? (c.stopped ? "alert" : "no alert") : c.stopped ? "stopped" : "allowed"}</em>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </>
        )}
      </section>
    </AppShell>
  );
}

export default Results;
