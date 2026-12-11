-- Phase 4: the phone line (IVR). Safe to run again: it never drops or changes existing tables.

CREATE TABLE IF NOT EXISTS ivr_calls (              -- one row per phone call, while it lasts
    call_sid   text PRIMARY KEY,                    -- Twilio's CallSid, or SIM-... for the staff app's simulator
    caller     text,
    patient_id text,                                -- who the caller says they are; trusted only when verified
    verified   boolean NOT NULL DEFAULT FALSE,
    step       text NOT NULL,
    silences   integer NOT NULL DEFAULT 0,          -- no key pressed, in a row
    failures   integer NOT NULL DEFAULT 0,          -- wrong date of birth
    data       jsonb NOT NULL DEFAULT '{}',         -- e.g. the times read out, so "press 2" means the same time
    simulated  boolean NOT NULL DEFAULT FALSE,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
