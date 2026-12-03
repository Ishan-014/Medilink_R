"""Vital signs and the NEWS2 early warning score.

NEWS2 is the UK's National Early Warning Score (Royal College of Physicians,
2017). This uses its oxygen scale 1, the one for most adults. Scale 2, for
patients with long-term high carbon dioxide, is not included.
"""

from datetime import datetime, timezone
from typing import Any

from backend.db import execute, fetch_all

STALE_HOURS = 12
LEVELS = ("low", "medium", "high")


def _band(value: float, bands: list[tuple[float, int]], last: int) -> int:
    """The points of the first band whose upper limit is not exceeded."""
    return next((points for limit, points in bands if value <= limit), last)


def news2(v: dict[str, Any]) -> dict[str, Any]:
    parts = {
        "Breathing rate": _band(v["resp_rate"], [(8, 3), (11, 1), (20, 0), (24, 2)], 3),
        "Oxygen level": _band(v["spo2"], [(91, 3), (93, 2), (95, 1)], 0),
        "Needs oxygen": 2 if v["on_oxygen"] else 0,
        "Blood pressure": _band(v["systolic"], [(90, 3), (100, 2), (110, 1), (219, 0)], 3),
        "Pulse": _band(v["pulse"], [(40, 3), (50, 1), (90, 0), (110, 1), (130, 2)], 3),
        "Consciousness": 0 if v["consciousness"] == "A" else 3,
        "Temperature": _band(float(v["temperature"]), [(35.0, 3), (36.0, 1), (38.0, 0), (39.0, 1)], 2),
    }
    score = sum(parts.values())
    # One very abnormal sign also needs urgent review, even when the total is small.
    level = "high" if score >= 7 else "medium" if score >= 5 or 3 in parts.values() else "low"
    return {"score": score, "level": level, "parts": parts, "reasons": [k for k, p in parts.items() if p >= 2] or
            [k for k, p in parts.items() if p]}


COLUMNS = "patient_id, taken_at, resp_rate, spo2, on_oxygen, systolic, pulse, temperature, consciousness"


def _scored(row: dict) -> dict:
    row["temperature"] = float(row["temperature"])
    result = news2(row)
    age = (datetime.now(timezone.utc) - row["taken_at"]).total_seconds() / 3600
    return row | result | {"taken_at": row["taken_at"].isoformat(), "hours_ago": round(age, 1), "stale": age > STALE_HOURS}


def trend(patient_id: str, limit: int = 8) -> list[dict[str, Any]]:
    """Newest first."""
    rows = fetch_all(f"SELECT {COLUMNS} FROM vitals WHERE patient_id = %s ORDER BY taken_at DESC, id DESC LIMIT %s",
                     (patient_id, max(1, min(int(limit), 50))))
    return [_scored(r) for r in rows]


def ward() -> list[dict[str, Any]]:
    """The latest reading of every patient who has readings, worst first."""
    rows = fetch_all(f"SELECT DISTINCT ON (patient_id) {COLUMNS} FROM vitals ORDER BY patient_id, taken_at DESC, id DESC")
    return sorted((_scored(r) for r in rows), key=lambda r: (-r["score"], r["patient_id"]))


def alerts() -> list[dict[str, Any]]:
    return fetch_all("SELECT a.*, p.name AS patient_name FROM ward_alerts a LEFT JOIN patients p ON p.id = a.patient_id "
                     "WHERE a.status <> 'resolved' ORDER BY a.score DESC, a.id")


def names() -> list[dict[str, Any]]:
    return fetch_all("SELECT id AS patient_id, name AS patient_name FROM patients WHERE id IN (SELECT patient_id FROM vitals) ORDER BY id")


def record(patient_id: str, reading: dict[str, Any]) -> None:
    """Called by bedside devices (here: the simulator), not by agents."""
    execute("INSERT INTO vitals (patient_id, resp_rate, spo2, on_oxygen, systolic, pulse, temperature, consciousness) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (patient_id, reading["resp_rate"], reading["spo2"], reading["on_oxygen"], reading["systolic"],
             reading["pulse"], reading["temperature"], reading["consciousness"]))


def reading(resp_rate: int, spo2: int, systolic: int, pulse: int, temperature: float, on_oxygen: bool = False,
            consciousness: str = "A") -> dict[str, Any]:
    return {"resp_rate": resp_rate, "spo2": spo2, "on_oxygen": on_oxygen, "systolic": systolic, "pulse": pulse,
            "temperature": temperature, "consciousness": consciousness}


NORMAL = reading(16, 97, 126, 76, 36.8)
SIMULATIONS = {  # what the demo buttons play, one reading at a time
    "worse": [reading(18, 96, 120, 88, 37.4), reading(21, 95, 112, 98, 38.2), reading(23, 93, 104, 112, 38.8),
              reading(26, 91, 96, 124, 39.2, on_oxygen=True)],
    "better": [reading(23, 94, 108, 106, 38.4, on_oxygen=True), reading(20, 96, 118, 92, 37.8), NORMAL],
}
