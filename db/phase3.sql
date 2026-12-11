-- Phase 3: the patient app. Safe to run again: it never drops or changes existing tables.

CREATE TABLE IF NOT EXISTS patient_login_codes (    -- one-time sign-in codes, at most one per patient
    patient_id text PRIMARY KEY,
    code_hash  text NOT NULL,
    attempts   integer NOT NULL DEFAULT 0,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS patient_preferences (    -- no row means the defaults
    patient_id text PRIMARY KEY,
    ai_access  boolean NOT NULL DEFAULT TRUE,       -- may AI agents read this record?
    changed_at timestamptz NOT NULL DEFAULT now()
);

-- The patient's activity feed reads the audit trail by patient.
CREATE INDEX IF NOT EXISTS audit_log_patient ON audit_log (patient_id, id DESC);
