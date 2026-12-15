CREATE TABLE owners (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    display_name      text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 60),
    monthly_cap_cents bigint NOT NULL DEFAULT 10000 CHECK (monthly_cap_cents BETWEEN 0 AND 100000),
    credit_cents      bigint NOT NULL DEFAULT 0 CHECK (credit_cents BETWEEN 0 AND 100000),
    frozen_at         timestamptz,
    created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE passkeys (
    credential_id bytea PRIMARY KEY,
    owner_id      uuid NOT NULL REFERENCES owners ON DELETE CASCADE,
    public_key    bytea NOT NULL,
    sign_count    bigint NOT NULL DEFAULT 0 CHECK (sign_count >= 0),
    transports    text[] NOT NULL DEFAULT '{}',
    created_at    timestamptz NOT NULL DEFAULT now(),
    last_used_at  timestamptz
);

CREATE TABLE sessions (
    id_hash    bytea PRIMARY KEY CHECK (length(id_hash) = 32),
    owner_id   uuid NOT NULL REFERENCES owners ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    CHECK (expires_at > created_at)
);

CREATE TABLE challenges (
    challenge    bytea PRIMARY KEY,
    purpose      text NOT NULL CHECK (purpose IN ('register', 'login', 'step_up', 'approve')),
    owner_id     uuid,
    request_id   uuid,
    nonce        bytea,
    terms        bytea,
    display_name text,
    expires_at   timestamptz NOT NULL
);
GRANT SELECT, INSERT, UPDATE ON owners TO allowance_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON passkeys, sessions, challenges TO allowance_app;
GRANT SELECT ON alembic_version TO allowance_app;
