-- Adds what MediLink needs. Safe to run again: it never drops or changes existing tables.

CREATE TABLE IF NOT EXISTS users (
    user_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    full_name     text NOT NULL,
    email         text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    role          text NOT NULL,
    is_active     boolean NOT NULL DEFAULT TRUE,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS patients (
    id                 text PRIMARY KEY,
    name               text NOT NULL,
    date_of_birth      date,
    gender             text,
    blood_group        text,
    phone              text,
    email              text,
    address            text,
    emergency_contact  text,
    insurance_provider text,
    policy_number      text,
    allergies          text,
    conditions         text,
    medications        text,
    lab_summary        text,
    diagnosis_summary  text,
    department         text,
    assigned_doctor    text,
    last_visit         date,
    next_appointment   timestamptz,
    appointment_status text
);

-- ---------------------------------------------------------------- new in phase 1

CREATE TABLE IF NOT EXISTS lab_results (
    id         bigserial PRIMARY KEY,
    patient_id text NOT NULL,
    test_code  text NOT NULL,
    value      numeric NOT NULL,
    unit       text NOT NULL,
    taken_on   date NOT NULL,
    UNIQUE (patient_id, test_code, taken_on)
);

CREATE TABLE IF NOT EXISTS appointment_slots (
    id         bigserial PRIMARY KEY,
    doctor     text NOT NULL,
    department text NOT NULL,
    start_at   timestamptz NOT NULL,
    patient_id text,
    reason     text,
    booked_by  text,
    UNIQUE (doctor, start_at)
);

CREATE TABLE IF NOT EXISTS clinical_notes (
    id         bigserial PRIMARY KEY,
    patient_id text NOT NULL,
    note       text NOT NULL,
    author     text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id          text PRIMARY KEY,
    patient_id  text NOT NULL,
    goal        text NOT NULL,
    status      text NOT NULL DEFAULT 'running',   -- running, done, failed, interrupted
    mode        text NOT NULL,                     -- ai, offline
    created_by  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    summary     text
);

CREATE TABLE IF NOT EXISTS agent_events (
    id         bigserial PRIMARY KEY,
    run_id     text NOT NULL REFERENCES agent_runs (id) ON DELETE CASCADE,
    agent      text NOT NULL,
    kind       text NOT NULL,
    data       jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS agent_events_run ON agent_events (run_id, id);

CREATE TABLE IF NOT EXISTS proposals (
    id            bigserial PRIMARY KEY,
    run_id        text,
    patient_id    text NOT NULL,
    proposed_by   text NOT NULL,
    server        text NOT NULL,
    tool          text NOT NULL,
    arguments     jsonb NOT NULL,
    title         text NOT NULL,
    reason        text NOT NULL,
    evidence      jsonb NOT NULL DEFAULT '[]',
    before        jsonb,
    gate          jsonb,
    status        text NOT NULL,                   -- pending, approved, rejected, blocked, stale, failed
    decided_by    text,
    decided_at    timestamptz,
    decision_note text,
    result        jsonb,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         bigserial PRIMARY KEY,
    actor      text NOT NULL,
    role       text NOT NULL,
    action     text NOT NULL,
    patient_id text,
    detail     jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);
