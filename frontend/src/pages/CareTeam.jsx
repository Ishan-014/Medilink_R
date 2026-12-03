import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  AlertTriangle, CalendarClock, ClipboardCheck, ClipboardList, FileSearch, HeartPulse, History, Lightbulb, Loader2, Network, Play,
  ScrollText, ShieldAlert, ShieldCheck, TestTube2, XCircle,
} from "lucide-react";

import AppShell from "../components/AppShell";
import ProposalCard from "../components/ProposalCard";
import StatusBadge from "../components/StatusBadge";
import { get, post, stream } from "../lib/api";

const AGENTS = {
  coordinator: ["Coordinator", Network, "Picks the agents"],
  records: ["Records", FileSearch, "Record and lab values"],
  vitals: ["Vitals", HeartPulse, "Early warning score"],
  safety: ["Safety", ShieldAlert, "Medicine dangers"],
  care_gaps: ["Care Gaps", TestTube2, "Overdue tests"],
  scheduling: ["Scheduling", CalendarClock, "Visits and slots"],
  verifier: ["Verifier", ClipboardCheck, "Checks the evidence"],
  planner: ["Planner", Lightbulb, "Proposes changes"],
  gate: ["Safety Gate", ShieldCheck, "Fixed rules, no AI"],
  summarizer: ["Summarizer", ScrollText, "Writes the result"],
};
const STAGES = [["coordinator"], ["records", "vitals", "safety", "care_gaps", "scheduling"], ["verifier"], ["planner"], ["gate"], ["summarizer"]];
const GOALS = ["Full case review", "Start amoxicillin", "Start paracetamol", "Book a follow-up"];
const STEP_MS = 170; // events are shown one by one so people can follow them

const EMPTY = { agents: {}, findings: [], proposals: [], log: [], calls: {}, summary: "", status: "idle" };

/** The screen state after one more event. */
function apply(view, e) {
  if (e.kind === "end") {
    return { ...view, status: e.status, summary: e.summary || view.summary };
  }
  const d = e.data;
  const before = view.agents[e.agent] || { state: "idle", calls: 0, text: "" };
  const agent = { ...before };
  const next = { ...view, agents: { ...view.agents, [e.agent]: agent } };
  if (e.kind === "start") Object.assign(agent, { state: "working", text: d.text });
  if (e.kind === "done") Object.assign(agent, { state: "done", text: d.text, team: d.team });
  if (e.kind === "fallback") agent.fallback = d.text;
  if (e.kind === "error") {
    Object.assign(agent, { state: "failed", text: d.text });
    next.error = d.text;
  }
  if (e.kind === "tool_start") agent.text = `${d.server}.${d.tool}`;
  if (e.kind === "tool_end") {
    agent.calls += 1;
    next.calls = { ...view.calls, [d.id]: { ...d, agent: e.agent } };
    next.log = [...view.log, { ...d, agent: e.agent, key: e.id }];
  }
  if (e.kind === "finding") next.findings = [...view.findings, { ...d, key: e.id }];
  if (e.kind === "proposal") next.proposals = [...view.proposals, d];
  if (e.kind === "done" && e.agent === "summarizer") next.summary = d.text;
  return next;
}

function AgentNode({ id, agent, asked }) {
  const [name, Icon, job] = AGENTS[id];
  const state = agent?.state || (asked === false ? "skipped" : "idle");
  return (
    <div className={`agent-node ${state}`}>
      <div className="agent-icon">{state === "working" ? <Loader2 size={18} className="spin" /> : <Icon size={18} />}</div>
      <div>
        <strong>{name}</strong>
        <span title={agent?.text}>{state === "skipped" ? "Not needed" : agent?.text || job}</span>
        {agent?.calls > 0 && <em>{agent.calls} MCP call{agent.calls > 1 ? "s" : ""}</em>}
        {agent?.fallback && <em className="bad">{agent.fallback}</em>}
      </div>
    </div>
  );
}

function Finding({ finding, calls }) {
  const [open, setOpen] = useState(false);
  const evidence = (finding.evidence || []).map((id) => calls[id]).filter(Boolean);
  return (
    <li className={`finding ${finding.ok ? finding.severity : "rejected"}`}>
      <button onClick={() => setOpen(!open)} aria-expanded={open}>
        {!finding.ok ? <XCircle size={16} /> : finding.severity === "info" ? <ClipboardList size={16} /> : <AlertTriangle size={16} />}
        <div>
          <strong>{finding.title}</strong>
          {finding.detail && <p>{finding.detail}</p>}
          {!finding.ok && <p className="bad">Removed by the verifier: {finding.problem}</p>}
          <span>
            {AGENTS[finding.agent]?.[0]}
            {finding.added && " · added because the agents missed it"}
            {evidence.length > 0 && ` · ${open ? "hide" : "show"} evidence`}
          </span>
        </div>
      </button>
      {open && evidence.map((c) => (
        <pre key={c.id}>{`${c.server}.${c.tool}  (${c.ms} ms)\n${JSON.stringify(c.data, null, 2)}`}</pre>
      ))}
    </li>
  );
}

function CareTeam() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [patients, setPatients] = useState([]);
  const [patientId, setPatientId] = useState(params.get("patient") || "PAT-101");
  const [goal, setGoal] = useState(GOALS[0]);
  const [runs, setRuns] = useState([]);
  const [run, setRun] = useState(null);
  const [view, setView] = useState(EMPTY);
  const [error, setError] = useState("");
  const queue = useRef([]);
  const runId = params.get("run");

  const loadRuns = () => get("/agents/runs").then(setRuns).catch(() => {});

  useEffect(() => {
    if (localStorage.getItem("role") !== "doctor") {
      navigate("/");
      return;
    }
    get("/doctor/patients").then((d) => setPatients(d.patients)).catch((e) => setError(e.message));
    loadRuns();
  }, []);

  // Follow the review named in the address bar, live or finished.
  useEffect(() => {
    setView(EMPTY);
    setRun(null);
    queue.current = [];
    if (!runId) return undefined;
    const stop = new AbortController();
    let timer;
    (async () => {
      try {
        const info = await get(`/agents/runs/${runId}`);
        if (stop.signal.aborted) return;
        setRun(info);
        setPatientId(info.patient_id);
        setGoal(info.goal);
        if (info.status !== "running") {
          let done = info.events.reduce(apply, { ...EMPTY, status: "running" });
          done = { ...done, status: info.status, summary: info.summary || "", proposals: info.proposals };
          setView(done);
          return;
        }
        setView({ ...EMPTY, status: "running" });
        timer = setInterval(() => {
          const e = queue.current.shift();
          if (!e) return;
          setView((v) => apply(v, e));
          if (e.kind === "end") {
            clearInterval(timer);
            loadRuns();
          }
        }, STEP_MS);
        await stream(`/agents/runs/${runId}/stream`, (e) => queue.current.push(e), stop.signal);
      } catch (e) {
        if (!stop.signal.aborted) setError(e.message);
      }
    })();
    return () => {
      stop.abort();
      clearInterval(timer);
    };
  }, [runId]);

  const start = async (event) => {
    event.preventDefault();
    setError("");
    try {
      const { run_id } = await post("/agents/runs", { patient_id: patientId, goal });
      setParams({ run: run_id });
    } catch (e) {
      setError(e.message);
    }
  };

  const replace = (p) => setView((v) => ({ ...v, proposals: v.proposals.map((x) => (x.id === p.id ? p : x)) }));
  const working = view.status === "running";
  const team = view.agents.coordinator?.team;
  const kept = view.findings.filter((f) => f.ok);
  const removed = view.findings.filter((f) => !f.ok);
  const order = { critical: 0, warning: 1, info: 2 };
  const shown = [...kept].sort((a, b) => order[a.severity] - order[b.severity]).concat(removed);

  return (
    <AppShell>
      <section className="dashboard-hero">
        <div>
          <div className="eyebrow-row">
            <span className="eyebrow">AGENT TEAM</span>
            <StatusBadge tone="success">Agents propose · You decide</StatusBadge>
          </div>
          <h1>Care Team</h1>
          <p>Several AI agents study one patient together. You see every step, and nothing changes without your approval.</p>
        </div>
      </section>

      <form className="data-card review-form" onSubmit={start}>
        <label>
          Patient
          <select value={patientId} onChange={(e) => setPatientId(e.target.value)} disabled={working}>
            {patients.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.id})</option>)}
          </select>
        </label>
        <label className="grow">
          What should the team do?
          <input value={goal} onChange={(e) => setGoal(e.target.value)} minLength={3} maxLength={500} required disabled={working} />
        </label>
        <button className="primary-button" disabled={working}>
          {working ? <Loader2 size={17} className="spin" /> : <Play size={17} />} {working ? "Working" : "Start review"}
        </button>
        <div className="goal-chips">
          {GOALS.map((g) => <button type="button" key={g} onClick={() => setGoal(g)} disabled={working}>{g}</button>)}
        </div>
      </form>

      {error && <div className="error-banner">{error}</div>}

      {run && (
        <>
          <section className="data-card agent-board" aria-label="Agents">
            {STAGES.map((stage, n) => (
              <div className="agent-stage" key={stage[0]}>
                {n > 0 && <div className="agent-arrow" aria-hidden="true">→</div>}
                <div className="agent-column">
                  {stage.map((id) => (
                    <AgentNode key={id} id={id} agent={view.agents[id]}
                      asked={n !== 1 || !team || team.includes(id)} />
                  ))}
                </div>
              </div>
            ))}
          </section>

          {view.summary && (
            <section className="data-card review-summary">
              <div>
                <span className="tiny-label">RESULT · {run.patient_name} · {run.goal}</span>
                <p>{view.summary}</p>
              </div>
              <StatusBadge tone={run.mode === "ai" ? "success" : "neutral"}>
                {run.mode === "ai" ? "AI agents" : "Offline planner (no AI key)"}
              </StatusBadge>
            </section>
          )}
          {["failed", "interrupted", "stopped"].includes(view.status) && (
            <div className="error-banner">This review {view.status === "failed" ? "failed" : `was ${view.status}`}. {view.error}</div>
          )}

          <div className="review-columns">
            <section className="data-card">
              <h2>Findings <span>{kept.length} kept{removed.length > 0 && `, ${removed.length} removed`}</span></h2>
              {shown.length === 0 && <p className="muted">Findings appear after the verifier has checked them.</p>}
              <ul className="findings">{shown.map((f) => <Finding key={f.key} finding={f} calls={view.calls} />)}</ul>
            </section>
            <section className="data-card">
              <h2>Proposed changes <span>{view.proposals.length}</span></h2>
              {view.proposals.length === 0 && (
                <p className="muted">{working ? "Proposals appear after the safety gate has checked them." : "The team proposed no change."}</p>
              )}
              {view.proposals.map((p) => <ProposalCard key={p.id} proposal={p} onChange={replace} />)}
            </section>
          </div>

          <section className="data-card">
            <h2>MCP calls <span>{view.log.length}</span></h2>
            <div className="call-log">
              {view.log.map((c) => (
                <div key={c.key} className={c.ok ? "" : "bad"}>
                  <span>{AGENTS[c.agent]?.[0]}</span><code>{c.server}.{c.tool}</code><em>{c.ok ? `${c.ms} ms` : c.error}</em>
                </div>
              ))}
            </div>
          </section>
        </>
      )}

      <section className="data-card">
        <h2><History size={17} /> Earlier reviews</h2>
        {runs.length === 0 && <p className="muted">None yet. Start the first one above.</p>}
        <div className="run-list">
          {runs.map((r) => (
            <button key={r.id} className={r.id === runId ? "active" : ""} onClick={() => setParams({ run: r.id })}>
              <strong>{r.patient_name || r.patient_id}</strong>
              <span>{r.goal}</span>
              <em>{r.status} · {new Date(r.created_at).toLocaleString()}</em>
            </button>
          ))}
        </div>
      </section>
    </AppShell>
  );
}

export default CareTeam;
