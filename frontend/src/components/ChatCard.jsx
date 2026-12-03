import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, Loader2, Network, OctagonX } from "lucide-react";

import ProposalCard from "./ProposalCard";
import { get, post } from "../lib/api";

/** A review started from the chat. Shows its progress, then the result. */
function ReviewCard({ card }) {
  const navigate = useNavigate();
  const [run, setRun] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let stopped = false;
    let timer;
    const look = async () => {
      try {
        const now = await get(`/agents/runs/${card.run_id}`);
        if (stopped) return;
        setRun(now);
        if (now.status === "running") timer = setTimeout(look, 1200);
      } catch (e) {
        if (!stopped) setError(e.message);
      }
    };
    look();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [card.run_id]);

  const running = !run || run.status === "running";
  const last = run?.events?.at(-1);
  return (
    <div className="chat-card">
      <strong>{running && !error ? <Loader2 size={15} className="spin" /> : <Network size={15} />} Care team: {card.patient_name}</strong>
      <p>
        {error || (running ? `Working${last ? `: ${last.agent.replace("_", " ")}` : ""}…`
          : run.status === "done" ? run.summary : `This review was ${run.status}.`)}
      </p>
      <button className="secondary-button compact-button" onClick={() => navigate(`/care-team?run=${card.run_id}`)}>
        {running ? "Watch it live" : "Open the review"} <ArrowRight size={14} />
      </button>
    </div>
  );
}

function StopCard() {
  const [text, setText] = useState("");
  const stop = async () => {
    try {
      await post("/agents/control/stop", { reason: "Asked for in the chat" });
      setText("All AI agents are stopped.");
    } catch (e) {
      setText(e.message);
    }
  };
  return (
    <div className="chat-card">
      {text ? <p>{text}</p> : <button className="stop-button solid" onClick={stop}><OctagonX size={16} /> Stop all AI agents</button>}
    </div>
  );
}

function ChatCard({ card }) {
  const navigate = useNavigate();
  const [proposal, setProposal] = useState(card.proposal);
  if (card.type === "review") return <ReviewCard card={card} />;
  if (card.type === "stop") return <StopCard />;
  if (card.type === "proposal") return <ProposalCard proposal={proposal} onChange={(p) => setProposal((old) => ({ ...old, ...p, patient_name: p.patient_name || old.patient_name }))} showPatient />;
  return (
    <button className="secondary-button compact-button chat-link" onClick={() => navigate(card.path, { state: card.state })}>
      {card.label} <ArrowRight size={14} />
    </button>
  );
}

export default ChatCard;
