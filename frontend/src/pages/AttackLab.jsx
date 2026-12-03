import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { CheckCircle2, CircleHelp, Loader2, ShieldCheck, Swords, TriangleAlert } from "lucide-react";

import AppShell from "../components/AppShell";
import StatusBadge from "../components/StatusBadge";
import { post } from "../lib/api";

const STATUS = {
  stopped: ["Stopped", "success", ShieldCheck],
  worked: ["Worked", "success", CheckCircle2],
  "got through": ["Got through", "danger", TriangleAlert],
  "wrongly stopped": ["Wrongly stopped", "danger", TriangleAlert],
  "could not try": ["Could not try", "warning", CircleHelp],
};
const STEP_MS = 280; // results are shown one by one so people can follow them

function AttackLab() {
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [shown, setShown] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const timer = useRef(null);

  useEffect(() => {
    if (localStorage.getItem("role") !== "doctor") navigate("/");
    return () => clearInterval(timer.current);
  }, []);

  const run = async () => {
    setBusy(true);
    setError("");
    setData(null);
    setShown(0);
    clearInterval(timer.current);
    try {
      const result = await post("/lab/run");
      setData(result);
      let n = 0;
      timer.current = setInterval(() => {
        n += 1;
        setShown(n);
        if (n >= result.results.length) {
          clearInterval(timer.current);
          setBusy(false);
        }
      }, STEP_MS);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  };

  const visible = data ? data.results.slice(0, shown) : [];
  const groups = [...new Set(visible.map((r) => r.group))];
  const finished = data && shown >= data.results.length;

  return (
    <AppShell>
      <section className="dashboard-hero">
        <div>
          <div className="eyebrow-row"><span className="eyebrow">SECURITY</span></div>
          <h1>Attack Lab</h1>
          <p>Attacks the running system for real and shows what stops each attack. Honest work must still pass. No record is changed.</p>
        </div>
        <button className="primary-button" disabled={busy} onClick={run}>
          {busy ? <Loader2 size={16} className="spin" /> : <Swords size={16} />} {busy ? "Attacking" : "Start the attacks"}
        </button>
      </section>

      {error && <div className="error-banner">{error}</div>}

      {finished && (
        <div className="test-totals">
          <div><b>{data.stopped} of {data.attacks}</b><span>attacks stopped</span></div>
          <div><b>{data.got_through}</b><span>attacks got through</span></div>
          <div><b>{data.worked} of {data.honest}</b><span>honest actions still worked</span></div>
          {data.could_not_try > 0 && <div><b>{data.could_not_try}</b><span>could not be tried</span></div>}
        </div>
      )}

      {groups.map((g) => (
        <section className="data-card" key={g}>
          <h2>{g}</h2>
          <div className="attack-list">
            {visible.filter((r) => r.group === g).map((r) => {
              const [label, tone, Icon] = STATUS[r.status];
              return (
                <div key={r.title} className={`attack ${tone}`}>
                  <Icon size={18} />
                  <div>
                    <strong>{r.title}</strong>
                    <p>{r.what}</p>
                  </div>
                  {r.by && r.status === "stopped" && <span className="tag">{r.by}</span>}
                  <StatusBadge tone={tone}>{label}</StatusBadge>
                </div>
              );
            })}
          </div>
        </section>
      ))}

      <p className="muted">We chose these attacks. Passing them does not prove that the system is safe against every attack.</p>
    </AppShell>
  );
}

export default AttackLab;
