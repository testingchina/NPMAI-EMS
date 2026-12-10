-- Layer 7 schema: website accounts. Runs last; nothing else depends on it.
-- (Emails are lower-cased by the website before they are stored or looked up -
-- see NPMAI_Server/website/app.py - so the plain UNIQUE below is case-safe.)
CREATE TABLE IF NOT EXISTS users (
    id             SERIAL PRIMARY KEY,
    name           TEXT NOT NULL,
    email          TEXT NOT NULL UNIQUE,
    password_hash  TEXT NOT NULL,
    building_id    TEXT NOT NULL,
    building_name  TEXT NOT NULL DEFAULT 'My Building',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
