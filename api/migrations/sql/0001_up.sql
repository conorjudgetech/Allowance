CREATE TABLE owners (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    display_name      text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 60),
    monthly_cap_cents bigint NOT NULL DEFAULT 10000 CHECK (monthly_cap_cents BETWEEN 0 AND 100000),
    credit_cents      bigint NOT NULL DEFAULT 0 CHECK (credit_cents BETWEEN 0 AND 100000),
    frozen_at         timestamptz,
    created_at        timestamptz NOT NULL DEFAULT now()
);
GRANT SELECT, INSERT, UPDATE ON owners TO allowance_app;
GRANT SELECT ON alembic_version TO allowance_app;
