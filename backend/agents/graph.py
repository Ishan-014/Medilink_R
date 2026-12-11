"""The care team as a LangGraph graph.

    coordinator -> specialists (at the same time) -> verifier -> planner -> gate -> summarizer
"""

import json
import logging
import threading
import uuid
from typing import Any, Callable

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from backend import consent, control
from backend.agents import ai, approvals, offline, verifier
from backend.agents.state import CareState
from backend.agents.team import SPECIALISTS
from backend.db import Json, audit, execute, fetch_one
from backend.mcp.gateway import GATEWAY, CallResult

__all__ = ["get_run", "start_review"]
log = logging.getLogger(__name__)


def emit(state: dict, agent: str, kind: str, /, **data: Any) -> None:
    """Every step of every agent passes here, so the emergency stop is checked here."""
    if kind != "error":
        control.require_running()
    execute("INSERT INTO agent_events (run_id, agent, kind, data) VALUES (%s, %s, %s, %s)",
            (state["run_id"], agent, kind, Json(data, dumps=lambda v: json.dumps(v, default=str))))


def _fell_back(state: dict, agent: str, exc: Exception) -> None:
    log.warning("The AI model failed in %s: %s", agent, exc)
    emit(state, agent, "fallback", text=f"The AI model failed ({type(exc).__name__}). The offline planner took over.")


def _think(state: dict, agent: str, name: str, *args: Any) -> Any:
    """Ask the AI. If it fails, say so and use the offline planner."""
    if state["mode"] == "ai":
        try:
            return getattr(ai, name)(*args)
        except Exception as exc:
            _fell_back(state, agent, exc)
    return getattr(offline, name)(*args)


def _caller(state: dict, agent: str, calls: list[Any], allowed: frozenset[str] | None = None) -> Callable:
    def call(server: str, tool: str, arguments: dict) -> CallResult:
        if "patient_id" in arguments:
            arguments = arguments | {"patient_id": state["patient_id"]}      # never another patient
        emit(state, agent, "tool_start", server=server, tool=tool, arguments=arguments)
        if allowed is not None and f"{server}.{tool}" not in allowed:
            r = CallResult(server, tool, arguments, ok=False, error="This agent may not use that tool.")
        else:
            r = GATEWAY.call(server, tool, arguments, "doctor")
        calls.append(r)
        emit(state, agent, "tool_end", id=r.id, server=server, tool=tool, ok=r.ok, ms=r.ms, error=r.error, data=r.data)
        return r
    return call


# ---------------------------------------------------------------- nodes

def coordinator(state: CareState) -> dict:
    emit(state, "coordinator", "start", text=state["goal"])
    r = GATEWAY.call("ehr", "get_patient", {"patient_id": state["patient_id"]}, "doctor")
    if not r.ok or not r.data:
        raise RuntimeError(r.error or "The patient was not found.")
    team = _think(state, "coordinator", "plan", state["goal"])
    emit(state, "coordinator", "done", team=team, text="Asked: " + ", ".join(SPECIALISTS[t].name for t in team))
    return {"patient": r.data | {"patient_id": state["patient_id"]}, "team": team}


def send_specialists(state: CareState) -> list[Send]:
    return [Send("specialist", dict(state) | {"specialist": key}) for key in state["team"]]


def specialist(state: dict) -> dict:
    spec = SPECIALISTS[state["specialist"]]
    calls: list[Any] = []
    call = _caller(state, spec.key, calls, spec.tools)
    emit(state, spec.key, "start", text=spec.job)
    found: list[dict] | None = None
    if state["mode"] == "ai":
        try:
            tools = [t for t in GATEWAY.tools("doctor") if f"{t['server']}.{t['name']}" in spec.tools]
            found = ai.investigate(spec, state["patient_id"], state["goal"], tools, call)
        except Exception as exc:
            _fell_back(state, spec.key, exc)
    if found is None:
        plan = offline.steps(spec.key, state["patient_id"], state["goal"], state["patient"].get("department"))
        found = offline.findings([call(*step) for step in plan])
    found = [f | {"agent": spec.key} for f in found]
    failed = [f"{spec.name} ({c.tool})" for c in calls if not c.ok]
    emit(state, spec.key, "done", text=f"{len(found)} finding(s)")
    return {"calls": calls, "findings": found, "missing": failed}


def verify(state: CareState) -> dict:
    emit(state, "verifier", "start", text="Checking every finding against its evidence.")
    calls: list[Any] = []
    missing: list[str] = []
    made = {c.id: c for c in state["calls"]}
    if "safety" in state["team"] and not any(c.tool == "review_medications" and c.ok for c in made.values()):
        r = _caller(state, "verifier", calls)("safety", "review_medications", {"patient_id": state["patient_id"]})
        made[r.id] = r
        if not r.ok:
            missing.append("current medicines")
    verified, rejected = [], 0
    for f in state["findings"]:
        problem = verifier.check(f, state["patient_id"], state["goal"], made)
        emit(state, "verifier", "finding", **f, ok=problem is None, problem=problem)
        if problem is None:
            verified.append(f)
        else:
            rejected += 1
    added = verifier.missed(verified, list(made.values()))
    for f in added:
        emit(state, "verifier", "finding", **f, ok=True, problem=None, added=True)
    verified = sorted(verified + added, key=lambda f: ("critical", "warning", "info").index(f["severity"]))
    emit(state, "verifier", "done", text=f"{len(verified) - len(added)} kept, {rejected} rejected, {len(added)} added")
    return {"verified": verified, "calls": calls, "missing": missing}


def planner(state: CareState) -> dict:
    emit(state, "planner", "start", text="Deciding what to propose.")
    made = {c.id for c in state["calls"] if c.ok}
    wanted = _think(state, "planner", "actions", state["patient"], state["goal"], state["verified"], state["calls"])
    wanted = [p | {"evidence": [e for e in p["evidence"] if e in made]} for p in wanted]
    emit(state, "planner", "done", text=f"{len(wanted)} change(s) proposed")
    return {"proposals": wanted}


def gate(state: CareState) -> dict:
    emit(state, "gate", "start", text="Checking each change with fixed rules.")
    rows = []
    for p in state["proposals"]:
        row = approvals.propose(p, "Care team", state["run_id"])
        emit(state, "gate", "proposal", **{k: row[k] for k in (
            "id", "title", "reason", "status", "tool", "arguments", "before", "gate")})
        rows.append(row)
    blocked = sum(r["status"] == "blocked" for r in rows)
    emit(state, "gate", "done", text=f"{len(rows) - blocked} allowed, {blocked} blocked")
    return {"proposals": rows}


def summarizer(state: CareState) -> dict:
    emit(state, "summarizer", "start", text="Writing the summary.")
    args = (state["patient"], state["goal"], state["verified"], state["proposals"], sorted(set(state["missing"])))
    text = _think(state, "summarizer", "summarize", *args) or offline.summarize(*args)
    emit(state, "summarizer", "done", text=text)
    return {"summary": text}


def _build() -> Any:
    g = StateGraph(CareState)
    for name, node in (("coordinator", coordinator), ("specialist", specialist), ("verifier", verify),
                       ("planner", planner), ("gate", gate), ("summarizer", summarizer)):
        g.add_node(name, node)
    g.add_edge(START, "coordinator")
    g.add_conditional_edges("coordinator", send_specialists, ["specialist"])
    g.add_edge("specialist", "verifier")
    g.add_edge("verifier", "planner")
    g.add_edge("planner", "gate")
    g.add_edge("gate", "summarizer")
    g.add_edge("summarizer", END)
    return g.compile()


GRAPH = _build()


# ---------------------------------------------------------------- running it

def start_review(patient_id: str, goal: str, user: dict, wait: bool = False) -> str:
    control.require_running()
    consent.require_ai(patient_id)          # the patient may have turned AI off in their app
    run_id = uuid.uuid4().hex[:12]
    mode = "ai" if ai.available() else "offline"
    execute("INSERT INTO agent_runs (id, patient_id, goal, mode, created_by) VALUES (%s, %s, %s, %s, %s)",
            (run_id, patient_id, goal, mode, user["email"]))
    audit(user["email"], user["role"], "review.started", patient_id, run=run_id, goal=goal)
    state: CareState = {"run_id": run_id, "patient_id": patient_id, "goal": goal, "mode": mode,
                        "calls": [], "findings": [], "missing": []}
    if wait:
        _run(state)
    else:
        threading.Thread(target=_run, args=(state,), daemon=True, name=f"review-{run_id}").start()
    return run_id


def _run(state: CareState) -> None:
    status, summary = "failed", None
    try:
        summary = GRAPH.invoke(state)["summary"]
        status = "done"
    except control.Stopped as exc:
        status = "stopped"
        emit(state, "coordinator", "error", text=str(exc))
    except Exception as exc:
        log.exception("Review %s failed", state["run_id"])
        emit(state, "coordinator", "error", text=str(exc))
    execute("UPDATE agent_runs SET status = %s, summary = %s, finished_at = now() WHERE id = %s",
            (status, summary, state["run_id"]))


def get_run(run_id: str) -> dict | None:
    return fetch_one("SELECT r.*, p.name AS patient_name FROM agent_runs r "
                     "LEFT JOIN patients p ON p.id = r.patient_id WHERE r.id = %s", (run_id,))
