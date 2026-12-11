import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { OctagonX, Play } from "lucide-react";

import { get, post } from "../lib/api";

/** A banner while the AI agents are stopped, with a way for a doctor to start them again. */
function AgentSwitch() {
  const doctor = localStorage.getItem("role") === "doctor";
  const [state, setState] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!localStorage.getItem("access_token")) return undefined;
    const load = () => get("/agents/control").then(setState).catch(() => {});
    load();
    const timer = setInterval(load, 3000);
    return () => clearInterval(timer);
  }, []);

  const start = async () => {
    setError("");
    try {
      setState(await post("/agents/control/start"));
    } catch (e) {
      setError(e.message);
    }
  };

  if (!state?.stopped) return null;
  return createPortal(
    <div className="stopped-banner" role="status">
      <OctagonX size={18} />
      <span>
        <strong>All AI agents are stopped</strong> by {state.changed_by}: {state.reason}. Ward alerts still work.
      </span>
      {doctor
        ? <button onClick={start}><Play size={14} /> Start again</button>
        : <em>A doctor can start them again.</em>}
      {error && <em>{error}</em>}
    </div>,
    document.body,
  );
}

export default AgentSwitch;
