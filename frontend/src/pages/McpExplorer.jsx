import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Lock, Play, RotateCw, Server, Wrench } from "lucide-react";

import AppShell from "../components/AppShell";
import StatusBadge from "../components/StatusBadge";
import { get, post } from "../lib/api";

const SAMPLE = { patient_id: "PAT-101", query: "Meera", drug: "ibuprofen", medications: "Warfarin 5 mg; Paracetamol", limit: 3, slot_id: 1, description: "Blood test", amount_inr: 300 };

function McpExplorer() {
  const navigate = useNavigate();
  const [servers, setServers] = useState([]);
  const [chosen, setChosen] = useState(null);
  const [values, setValues] = useState({});
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = () => get("/mcp/servers").then(setServers).catch((e) => setError(e.message));

  useEffect(() => {
    if (localStorage.getItem("role") !== "doctor") {
      navigate("/");
      return undefined;
    }
    load();
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, []);

  const pick = (server, tool) => {
    setChosen({ server, tool });
    setResult(null);
    const fields = Object.keys(tool.schema.properties || {});
    setValues(Object.fromEntries(fields.filter((f) => f in SAMPLE).map((f) => [f, SAMPLE[f]])));
  };

  const call = async (event) => {
    event.preventDefault();
    setBusy("call");
    const filled = Object.entries(values).filter(([, v]) => v !== "");
    const args = Object.fromEntries(filled.map(([k, v]) => [k, ["limit", "slot_id", "amount_inr"].includes(k) ? Number(v) : v]));
    try {
      setResult(await post("/mcp/call", { server: chosen.server, tool: chosen.tool.name, arguments: args }));
      load();
    } catch (e) {
      setResult({ ok: false, error: e.message });
    } finally {
      setBusy("");
    }
  };

  const restart = async (name) => {
    setBusy(name);
    try {
      await post(`/mcp/servers/${name}/restart`);
    } catch (e) {
      setError(e.message);
    }
    await load();
    setBusy("");
  };

  return (
    <AppShell>
      <section className="dashboard-hero">
        <div>
          <div className="eyebrow-row">
            <span className="eyebrow">MODEL CONTEXT PROTOCOL</span>
            <StatusBadge tone="success">{servers.filter((s) => s.online).length} of {servers.length} servers online</StatusBadge>
          </div>
          <h1>MCP Explorer</h1>
          <p>Each hospital system is its own MCP server. The gateway asks each server for its tools when it starts, and checks every call.</p>
        </div>
      </section>

      {error && <div className="error-banner">{error}</div>}

      <div className="mcp-layout">
        <div className="mcp-servers">
          {servers.map((s) => (
            <section className="data-card" key={s.name}>
              <div className="mcp-server-head">
                <h2><Server size={17} /> {s.name}</h2>
                <StatusBadge tone={s.online ? "success" : "danger"}>{s.online ? "Online" : "Offline"}</StatusBadge>
                <button className="icon-button" title={`Restart ${s.name}`} disabled={busy === s.name} onClick={() => restart(s.name)}>
                  <RotateCw size={15} className={busy === s.name ? "spin" : ""} />
                </button>
              </div>
              <p className="muted">
                {s.calls} calls{s.last_ms !== null && `, last took ${s.last_ms} ms`} · started {s.starts}×
                {s.resources.length > 0 && ` · resources: ${s.resources.join(", ")}`}
                {s.prompts.length > 0 && ` · prompts: ${s.prompts.join(", ")}`}
              </p>
              <div className="tool-list">
                {s.tools.map((t) => (
                  <button key={t.name} className={chosen?.server === s.name && chosen.tool.name === t.name ? "active" : ""}
                    onClick={() => pick(s.name, t)}>
                    {t.read_only ? <Wrench size={14} /> : <Lock size={14} />}
                    <code>{t.name}</code>
                    <span className={t.read_only ? "tag" : "tag write"}>{t.read_only ? "read" : "needs approval"}</span>
                    {t.roles.includes("receptionist") && <span className="tag">receptionist</span>}
                  </button>
                ))}
              </div>
            </section>
          ))}
        </div>

        <section className="data-card mcp-try">
          <h2>Try a tool</h2>
          {!chosen && <p className="muted">Choose a tool on the left.</p>}
          {chosen && (
            <form onSubmit={call}>
              <code>{chosen.server}.{chosen.tool.name}</code>
              <p>{chosen.tool.description}</p>
              {Object.keys(chosen.tool.schema.properties || {}).map((field) => (
                <label key={field}>
                  {field}
                  <input value={values[field] ?? ""} onChange={(e) => setValues({ ...values, [field]: e.target.value })}
                    required={(chosen.tool.schema.required || []).includes(field)} />
                </label>
              ))}
              <button className="primary-button" disabled={busy === "call"}><Play size={15} /> Call</button>
            </form>
          )}
          {result && (
            <pre className={result.ok ? "" : "bad"}>
              {result.ok ? `OK, ${result.ms} ms\n\n${JSON.stringify(result.data, null, 2)}` : `Refused or failed:\n${result.error}`}
            </pre>
          )}
        </section>
      </div>
    </AppShell>
  );
}

export default McpExplorer;
