"""Emergency stop for every AI agent.

While stopped: no review starts, a running one ends at its next step, nothing new
is proposed, and nothing an agent proposed can be carried out. Ward alerts and
the records people read keep working. A restart does not undo it.
"""

from typing import Any

from backend.db import audit, fetch_one, execute

MESSAGE = "The AI agents are stopped. A doctor can start them again."


class Stopped(Exception):
    def __init__(self) -> None:
        super().__init__(MESSAGE)


def state() -> dict[str, Any]:
    row = fetch_one("SELECT stopped, reason, changed_by, changed_at::text FROM agent_control WHERE id = 1")
    return row or {"stopped": False, "reason": None, "changed_by": None, "changed_at": None}


def require_running() -> None:
    if state()["stopped"]:
        raise Stopped()


def switch(stopped: bool, reason: str, user: dict) -> dict[str, Any]:
    changed = execute(
        "INSERT INTO agent_control (id, stopped, reason, changed_by) VALUES (1, %s, %s, %s) "
        "ON CONFLICT (id) DO UPDATE SET stopped = EXCLUDED.stopped, reason = EXCLUDED.reason, "
        "changed_by = EXCLUDED.changed_by, changed_at = now() WHERE agent_control.stopped <> EXCLUDED.stopped",
        (stopped, reason, user["email"]))
    if changed:
        audit(user["email"], user["role"], "agents.stopped" if stopped else "agents.started", None, title=reason)
    return state()
