-- Phase 2. Safe to run again: it never drops or changes existing tables.

CREATE TABLE IF NOT EXISTS vitals (
    id            bigserial PRIMARY KEY,
    patient_id    text NOT NULL,
    taken_at      timestamptz NOT NULL DEFAULT now(),
    resp_rate     integer NOT NULL,
    spo2          integer NOT NULL,
    on_oxygen     boolean NOT NULL DEFAULT FALSE,
    systolic      integer NOT NULL,
    pulse         integer NOT NULL,
    temperature   numeric(3, 1) NOT NULL,
    consciousness text NOT NULL DEFAULT 'A'        -- A (alert), C, V, P or U
);
CREATE INDEX IF NOT EXISTS vitals_patient ON vitals (patient_id, taken_at DESC);

CREATE TABLE IF NOT EXISTS ward_alerts (
    id         bigserial PRIMARY KEY,
    patient_id text NOT NULL,
    score      integer NOT NULL,
    level      text NOT NULL,                      -- medium, high
    reasons    jsonb NOT NULL DEFAULT '[]',
    status     text NOT NULL DEFAULT 'open',       -- open, acknowledged, resolved
    run_id     text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    handled_by text
);
-- at most one active alert per patient
CREATE UNIQUE INDEX IF NOT EXISTS ward_alerts_active ON ward_alerts (patient_id) WHERE status <> 'resolved';

CREATE TABLE IF NOT EXISTS documents (
    id          bigserial PRIMARY KEY,
    owner       text NOT NULL,
    filename    text NOT NULL,
    pages       integer NOT NULL,
    uploaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS document_pages (
    document_id bigint NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    page        integer NOT NULL,
    text        text NOT NULL,
    PRIMARY KEY (document_id, page)
);

CREATE TABLE IF NOT EXISTS invoices (
    id           bigserial PRIMARY KEY,
    patient_id   text NOT NULL,
    description  text NOT NULL,
    amount_paise integer NOT NULL CHECK (amount_paise > 0),
    status       text NOT NULL DEFAULT 'unpaid',   -- unpaid, paid, void
    created_by   text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    paid_at      timestamptz
);

CREATE TABLE IF NOT EXISTS payments (
    id           bigserial PRIMARY KEY,
    invoice_id   bigint NOT NULL REFERENCES invoices (id),
    provider     text NOT NULL,                    -- razorpay (test mode), simulator
    order_id     text NOT NULL UNIQUE,
    payment_id   text UNIQUE,
    amount_paise integer NOT NULL,
    status       text NOT NULL DEFAULT 'created',  -- created, paid, failed, extra (invoice was already paid)
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS benchmarks (
    id         bigserial PRIMARY KEY,
    result     jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS agent_control (         -- emergency stop: one row
    id         integer PRIMARY KEY CHECK (id = 1),
    stopped    boolean NOT NULL,
    reason     text,
    changed_by text,
    changed_at timestamptz NOT NULL DEFAULT now()
);
