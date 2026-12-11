"""Ward Sentinel: watches vital signs and acts before anyone asks.

Every few seconds it reads the ward through MCP. When a patient gets worse it
raises one alert and starts a care team review. The review can only propose,
like any other. If the Sentinel cannot see the ward, it says so.
During an emergency stop it still raises alerts (they are fixed rules, not AI).
The reviews start when the agents do.
"""

import logging
import threading
from datetime import datetime, timezone
from typing import Any

from backend import consent, control
from backend.agents import graph
from backend.db import Json, audit, execute, fetch_one
from backend.mcp.gateway import GATEWAY
from backend.services import vitals_service
from backend.services.vitals_service import LEVELS

log = logging.getLogger(__name__)
EVERY_S = 4
NAME = "Ward Sentinel"
STATUS: dict[str, Any] = {"running": False, "ok": None, "error": None, "last_check": None, "watching": 0}


def check_once() -> list[dict]:
    """One look at the ward. Returns what it did."""
    r = GATEWAY.call("vitals", "get_ward_overview", {}, "system")
    STATUS.update(ok=r.ok, error=r.error, last_check=datetime.now(timezone.utc).isoformat())
    if not r.ok:
        return []
    STATUS["watching"] = len(r.data)
    done = []
    for row in r.data:
        if row["stale"]:                 # an old reading proves nothing, good or bad
            continue
        active = fetch_one("SELECT * FROM ward_alerts WHERE patient_id = %s AND status <> 'resolved'", (row["patient_id"],))
        if row["level"] == "low":
            if active:
                execute("UPDATE ward_alerts SET status = 'resolved', score = %s, updated_at = now() WHERE id = %s",
                        (row["score"], active["id"]))
                audit(NAME, "agent", "alert.resolved", row["patient_id"], score=row["score"])
                done.append({"patient_id": row["patient_id"], "action": "resolved"})
        elif active is None:
            done.append(_raise(row))
        elif LEVELS.index(row["level"]) > LEVELS.index(active["level"]):
            done.append(_raise(row, active))
        elif active["run_id"] is None and not control.state()["stopped"]:      # it waited for the agents
            done.append({"patient_id": row["patient_id"], "action": "review started", "run_id": _review(row, active["id"])})
        elif row["score"] != active["score"]:      # a lower level is kept, so a second drop alerts again
            execute("UPDATE ward_alerts SET score = %s, level = %s, reasons = %s, updated_at = now() WHERE id = %s",
                    (row["score"], row["level"], Json(row["reasons"]), active["id"]))
    return done


def _raise(row: dict, active: dict | None = None) -> dict:
    if active:       # it got worse: alert again, even if someone had acknowledged it
        execute("UPDATE ward_alerts SET score = %s, level = %s, reasons = %s, status = 'open', handled_by = NULL, "
                "updated_at = now() WHERE id = %s", (row["score"], row["level"], Json(row["reasons"]), active["id"]))
        alert_id = active["id"]
    else:
        alert_id = fetch_one("INSERT INTO ward_alerts (patient_id, score, level, reasons) VALUES (%s, %s, %s, %s) RETURNING id",
                             (row["patient_id"], row["score"], row["level"], Json(row["reasons"])))["id"]
    audit(NAME, "agent", "alert.raised", row["patient_id"], score=row["score"], level=row["level"])
    return {"patient_id": row["patient_id"], "action": "worse" if active else "raised", "run_id": _review(row, alert_id)}


def _review(row: dict, alert_id: int) -> str | None:
    goal = f"Early warning: NEWS2 score {row['score']} ({row['level']}). Full case review"
    try:
        run_id = graph.start_review(row["patient_id"], goal, {"email": NAME, "role": "agent"})
    except (control.Stopped, consent.NoConsent):      # the alert stands; only the AI review waits
        run_id = None
    execute("UPDATE ward_alerts SET run_id = %s WHERE id = %s", (run_id, alert_id))
    return run_id


def alerts() -> list[dict]:
    return vitals_service.alerts()


def acknowledge(alert_id: int, user: dict) -> bool:
    row = fetch_one("UPDATE ward_alerts SET status = 'acknowledged', handled_by = %s, updated_at = now() "
                    "WHERE id = %s AND status = 'open' RETURNING patient_id", (user["email"], alert_id))
    if row:
        audit(user["email"], user["role"], "alert.acknowledged", row["patient_id"], alert=alert_id)
    return row is not None


# ------------------------------------------------------------ running it

_stop = threading.Event()
_thread: threading.Thread | None = None


def _loop() -> None:
    while not _stop.wait(EVERY_S):
        try:
            check_once()
        except Exception as exc:
            log.exception("Sentinel check failed")
            STATUS.update(ok=False, error=f"The check failed ({type(exc).__name__}).")
    STATUS["running"] = False


def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    STATUS["running"] = True
    _thread = threading.Thread(target=_loop, name="ward-sentinel", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
    if _thread:
        _thread.join(EVERY_S + 5)
