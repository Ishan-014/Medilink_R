"""The agents and what each one may touch."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Specialist:
    key: str
    name: str
    job: str
    tools: frozenset[str]          # "server.tool"


SPECIALISTS = {s.key: s for s in (
    Specialist("records", "Records Agent", "Read the patient's record and lab values. Report what stands out.",
               frozenset({"ehr.get_patient_summary", "ehr.get_lab_results", "ehr.list_clinical_notes"})),
    Specialist("vitals", "Vitals Agent", "Read the bedside readings and the early warning score. Report change.",
               frozenset({"vitals.get_vitals_trend"})),
    Specialist("safety", "Safety Agent", "Check the current medicines, and any medicine named in the goal, for danger.",
               frozenset({"safety.review_medications", "safety.check_new_drug"})),
    Specialist("care_gaps", "Care Gaps Agent", "Find tests that are overdue for this patient.",
               frozenset({"safety.find_care_gaps"})),
    Specialist("scheduling", "Scheduling Agent", "See booked appointments and find the next free slots.",
               frozenset({"scheduling.list_patient_appointments", "scheduling.find_slots",
                          "ehr.get_patient_appointment_info"})),
)}

SEVERITIES = ("critical", "warning", "info")
