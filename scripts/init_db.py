"""Create missing tables and add demo data. Never changes rows that already exist.

    python -m scripts.init_db             # tables, demo users, demo patients
    python -m scripts.init_db --no-demo   # tables only
"""

import argparse
import os
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pwdlib import PasswordHash

from backend.db import connect, fetch_all, fetch_one
from backend.services.vitals_service import NORMAL, reading

TODAY = date.today()


def _ago(days: int) -> date:
    return TODAY - timedelta(days=days)


DOCTORS = {"Cardiology": "Dr. Kavya Menon", "General Medicine": "Dr. Arjun Iyer", "Pulmonology": "Dr. Leela Bose"}

# Made-up people. Each one shows something different in the demo.
PATIENTS = [
    dict(id="PAT-001", name="Aarav Sharma", date_of_birth=date(2001, 5, 14), gender="Male", blood_group="O+",
         phone="9876500001", email="aarav.sharma@demo.medilink", allergies="Penicillin", conditions="Mild asthma",
         medications="Salbutamol inhaler", lab_summary="Peak flow within expected range.",
         diagnosis_summary="Mild intermittent asthma", department="Pulmonology"),
    dict(id="PAT-101", name="Meera Nair", date_of_birth=date(1959, 3, 2), gender="Female", blood_group="B+",
         phone="9876500101", email="meera.nair@demo.medilink", allergies="Sulfa drugs",
         conditions="Atrial fibrillation; Hypertension; Osteoarthritis",
         medications="Warfarin 5 mg; Amlodipine 5 mg; Ibuprofen 400 mg",
         lab_summary="INR above target at last check.", diagnosis_summary="Atrial fibrillation on anticoagulation",
         department="Cardiology"),
    dict(id="PAT-102", name="Rohan Kapoor", date_of_birth=date(1972, 8, 19), gender="Male", blood_group="A+",
         phone="9876500102", email="rohan.kapoor@demo.medilink", allergies="None",
         conditions="Type 2 diabetes; Chronic kidney disease", medications="Metformin 1000 mg; Lisinopril 10 mg",
         lab_summary="Kidney function has fallen.", diagnosis_summary="Type 2 diabetes with kidney disease",
         department="General Medicine"),
    dict(id="PAT-103", name="Sara Thomas", date_of_birth=date(1992, 1, 27), gender="Female", blood_group="O-",
         phone="9876500103", email="sara.thomas@demo.medilink", allergies="Penicillin",
         conditions="Asthma; Migraine", medications="Salbutamol inhaler; Propranolol 40 mg",
         lab_summary="No recent laboratory tests.", diagnosis_summary="Asthma and migraine", department="Pulmonology"),
    dict(id="PAT-104", name="Vikram Rao", date_of_birth=date(1981, 11, 8), gender="Male", blood_group="AB+",
         phone="9876500104", email="vikram.rao@demo.medilink", allergies="None",
         conditions="High cholesterol; Hypothyroidism",
         medications="Simvastatin 40 mg; Levothyroxine 100 mcg; Clarithromycin 500 mg",
         lab_summary="Thyroid test is old.", diagnosis_summary="High cholesterol, hypothyroidism",
         department="General Medicine"),
    dict(id="PAT-105", name="Anita Desai", date_of_birth=date(1997, 6, 30), gender="Female", blood_group="A-",
         phone="9876500105", email="anita.desai@demo.medilink", allergies="None",
         conditions="Seasonal allergic rhinitis", medications="Cetirizine 10 mg",
         lab_summary="Routine blood count normal.", diagnosis_summary="Seasonal allergic rhinitis",
         department="General Medicine"),
    dict(id="PAT-106", name="David Joseph", date_of_birth=date(1954, 9, 12), gender="Male", blood_group="B-",
         phone="9876500106", email="david.joseph@demo.medilink", allergies="Penicillin (rash and swelling)",
         conditions="Heart failure; Chest infection",
         medications="Amoxicillin 500 mg; Furosemide 40 mg; Spironolactone 25 mg",
         lab_summary="Potassium raised.", diagnosis_summary="Heart failure with chest infection",
         department="Cardiology"),
]

LABS = [  # patient, test, value, unit, days ago
    ("PAT-101", "INR", 4.1, "", 12), ("PAT-101", "INR", 2.6, "", 45), ("PAT-101", "CREATININE", 88, "umol/L", 60),
    ("PAT-101", "POTASSIUM", 4.3, "mmol/L", 60),
    ("PAT-102", "HBA1C", 9.1, "%", 240), ("PAT-102", "EGFR", 28, "mL/min", 20), ("PAT-102", "EGFR", 41, "mL/min", 200),
    ("PAT-102", "POTASSIUM", 5.6, "mmol/L", 20),
    ("PAT-104", "TSH", 3.1, "mIU/L", 500), ("PAT-104", "LDL", 3.9, "mmol/L", 90),
    ("PAT-105", "HEMOGLOBIN", 13.4, "g/dL", 30),
    ("PAT-106", "POTASSIUM", 5.9, "mmol/L", 5), ("PAT-106", "CREATININE", 118, "umol/L", 5),
]

WARD = {  # a steady state for each monitored patient
    "PAT-101": reading(17, 96, 132, 82, 36.9), "PAT-102": NORMAL,
    "PAT-104": reading(15, 98, 121, 70, 36.6), "PAT-106": reading(19, 95, 116, 88, 37.6),
}

INVOICES = [("PAT-102", "Consultation, General Medicine", 500), ("PAT-104", "Laboratory tests", 850)]

USERS = [("Dr. Demo", "doctor@medilink.demo", "doctor123", "doctor"),
         ("Receptionist Demo", "reception@medilink.demo", "reception123", "receptionist")]

VIEW_COLUMNS = ["date_of_birth", "gender", "phone", "email", "address", "emergency_contact", "insurance_provider",
                "policy_number", "department", "assigned_doctor", "last_visit", "next_appointment",
                "appointment_status"]


def columns(table: str) -> set[str]:
    return {r["column_name"] for r in fetch_all(
        "SELECT column_name FROM information_schema.columns WHERE table_name = %s AND table_schema = 'public'", (table,))}


def create_tables() -> None:
    with connect() as conn, conn.cursor() as cursor:
        for name in ("schema.sql", "phase2.sql", "phase3.sql", "phase4.sql"):
            cursor.execute((ROOT / "db" / name).read_text(encoding="utf-8"))


def create_view() -> None:
    if columns("receptionist_patient_view"):
        return
    extra = [c for c in VIEW_COLUMNS if c in columns("patients")]
    with connect() as conn, conn.cursor() as cursor:
        cursor.execute(
            "CREATE VIEW receptionist_patient_view AS SELECT id AS patient_id, "
            "split_part(name, ' ', 1) AS first_name, "
            "trim(substr(name, length(split_part(name, ' ', 1)) + 1)) AS last_name"
            + "".join(f", {c}" for c in extra) + " FROM patients")


def add_demo() -> None:
    hasher = PasswordHash.recommended()
    present = columns("patients")
    with connect() as conn, conn.cursor() as cursor:
        for name, email, password, role in USERS:
            cursor.execute("SELECT 1 FROM users WHERE email = %s", (email,))
            if not cursor.fetchone():
                cursor.execute("INSERT INTO users (full_name, email, password_hash, role) VALUES (%s, %s, %s, %s)",
                               (name, email, hasher.hash(password), role))
        for n, patient in enumerate(PATIENTS):
            row = patient | dict(
                address=f"{12 + n} Lake Road, Kochi", emergency_contact=f"98765009{n:02d}",
                insurance_provider="Demo Health Insurance", policy_number=f"DHI-{1000 + n}",
                assigned_doctor=DOCTORS[patient["department"]], last_visit=_ago(30 + 11 * n),
                appointment_status="None")
            row = {k: v for k, v in row.items() if k in present}
            cursor.execute(
                f"INSERT INTO patients ({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))}) "
                "ON CONFLICT (id) DO NOTHING", list(row.values()))
        for patient_id, test, value, unit, days in LABS:
            cursor.execute("INSERT INTO lab_results (patient_id, test_code, value, unit, taken_on) "
                           "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                           (patient_id, test, value, unit, _ago(days)))
        for patient_id, v in WARD.items():
            # In demo mode, readings older than 6 hours get fresh ones on top, so the ward is not "old" on the day.
            cursor.execute("SELECT 1 FROM vitals WHERE patient_id = %s AND (NOT %s OR taken_at > now() - interval '6 hours') LIMIT 1",
                           (patient_id, os.getenv("MEDILINK_DEMO_LOGIN") == "1"))
            for n in range(0 if cursor.fetchone() else 6):
                cursor.execute(
                    "INSERT INTO vitals (patient_id, taken_at, resp_rate, spo2, on_oxygen, systolic, pulse, temperature, "
                    "consciousness) VALUES (%s, now() - make_interval(mins => %s), %s, %s, %s, %s, %s, %s, %s)",
                    (patient_id, 30 * (6 - n), v["resp_rate"], v["spo2"], v["on_oxygen"], v["systolic"] + n % 3,
                     v["pulse"] + n % 2, v["temperature"], v["consciousness"]))
        cursor.execute("SELECT 1 FROM invoices LIMIT 1")
        for patient_id, description, rupees in [] if cursor.fetchone() else INVOICES:
            cursor.execute("INSERT INTO invoices (patient_id, description, amount_paise, created_by) VALUES (%s, %s, %s, %s)",
                           (patient_id, description, rupees * 100, "Demo data"))
        for department, doctor in DOCTORS.items():
            for day in range(1, 11):
                when = TODAY + timedelta(days=day)
                if when.weekday() == 6:
                    continue
                for hour in (4, 6, 9):      # UTC
                    cursor.execute("INSERT INTO appointment_slots (doctor, department, start_at) VALUES (%s, %s, %s) "
                                   "ON CONFLICT DO NOTHING",
                                   (doctor, department, datetime.combine(when, time(hour, 30), timezone.utc)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-demo", action="store_true", help="create tables only")
    args = parser.parse_args()
    create_tables()
    create_view()
    if not args.no_demo:
        add_demo()
    print(f"Ready: {fetch_one('SELECT count(*) AS n FROM patients')['n']} patients, "
          f"{fetch_one('SELECT count(*) AS n FROM users')['n']} users.")


if __name__ == "__main__":
    main()
