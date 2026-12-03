import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { OctagonX, Play } from "lucide-react";

import { get, post } from "../lib/api";

/** The emergency stop for all AI agents: a button in the top bar, and a banner while they are stopped. */
function AgentSwitch() {
  const doctor = localStorage.getItem("role") === "doctor";
  const [state, setState] = useState(null);
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!localStorage.getItem("access_token")) return undefined;
    const load = () => get("/agents/control").then(setState).catch(() => {});
    load();
    const timer = setInterval(load, 3000);
    return () => clearInterval(timer);
  }, []);

  const send = async (path, body) => {
    setError("");
    try {
      setState(await post(path, body));
      setAsking(false);
      setReason("");
    } catch (e) {
      setError(e.message);
    }
  };

  if (!state) return null;
  return (
    <>
      {!state.stopped && (
        <button className="stop-button" onClick={() => setAsking(true)} title="Stop every AI agent now">
          <OctagonX size={16} /> Stop AI
        </button>
      )}
      {state.stopped && createPortal(
        <div className="stopped-banner" role="status">
          <OctagonX size={18} />
          <span>
            <strong>All AI agents are stopped</strong> by {state.changed_by}: {state.reason}. Ward alerts still work.
          </span>
          {doctor
            ? <button onClick={() => send("/agents/control/start")}><Play size={14} /> Start again</button>
            : <em>A doctor can start them again.</em>}
          {error && <em>{error}</em>}
        </div>, document.body)}
      {asking && createPortal(
        <div className="modal-back" role="dialog" aria-modal="true" aria-label="Stop all AI agents">
          <form className="modal-box danger" onSubmit={(e) => { e.preventDefault(); send("/agents/control/stop", { reason }); }}>
            <h2 className="modal-title">Stop all AI agents?</h2>
            <p className="muted">
              Running reviews end now. Nothing new is proposed, and nothing the AI proposed can be approved. Records and ward alerts keep working.
            </p>
            <input autoFocus aria-label="Why" placeholder="Why? (optional)" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} />
            {error && <p className="bad">{error}</p>}
            <div className="modal-actions">
              <button type="button" className="secondary-button" onClick={() => setAsking(false)}>Cancel</button>
              <button className="stop-button solid"><OctagonX size={16} /> Stop them</button>
            </div>
          </form>
        </div>, document.body)}
    </>
  );
}

export default AgentSwitch;
