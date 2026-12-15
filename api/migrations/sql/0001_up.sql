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

CREATE TABLE agents (
    id                       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id                 uuid NOT NULL REFERENCES owners,
    name                     text NOT NULL CHECK (length(name) BETWEEN 1 AND 40),
    token_hash               bytea CHECK (length(token_hash) = 32),
    monthly_limit_cents      bigint NOT NULL,
    per_resource_limit_cents bigint NOT NULL,
    ask_above_cents          bigint NOT NULL,
    kinds                    text[] NOT NULL DEFAULT '{}' CHECK (kinds <@ ARRAY['server', 'database', 'gpu']),
    max_per_hour             integer NOT NULL DEFAULT 10 CHECK (max_per_hour BETWEEN 0 AND 1000),
    lease_days               integer NOT NULL DEFAULT 7 CHECK (lease_days BETWEEN 1 AND 90),
    paused_at                timestamptz,
    paused_reason            text CHECK (length(paused_reason) <= 500),
    created_at               timestamptz NOT NULL DEFAULT now(),
    archived_at              timestamptz,
    UNIQUE (owner_id, id),
    CONSTRAINT agents_limits CHECK (0 <= ask_above_cents AND ask_above_cents <= per_resource_limit_cents
        AND per_resource_limit_cents <= monthly_limit_cents AND monthly_limit_cents <= 100000),
    CONSTRAINT agents_paused CHECK ((paused_at IS NULL) = (paused_reason IS NULL))
);
CREATE UNIQUE INDEX agents_live_token ON agents (token_hash) WHERE archived_at IS NULL;
CREATE UNIQUE INDEX agents_live_name ON agents (owner_id, name) WHERE archived_at IS NULL;

CREATE TABLE requests (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id            uuid NOT NULL,
    agent_id            uuid NOT NULL,
    idempotency_key     text NOT NULL CHECK (length(idempotency_key) BETWEEN 1 AND 200),
    kind                text NOT NULL CHECK (kind IN ('server', 'database', 'gpu')),
    size                text NOT NULL CHECK (size ~ '^[A-Za-z0-9_]{1,40}$'),
    region              text NOT NULL CHECK (region ~ '^[a-z0-9]{1,40}$'),
    name                text NOT NULL CHECK (name ~ '^agt-[a-z0-9-]{1,36}$'),
    monthly_cents       bigint NOT NULL CHECK (monthly_cents > 0),
    currency            text NOT NULL CHECK (currency = 'EUR'),
    reason              text NOT NULL DEFAULT '' CHECK (length(reason) <= 500),
    outcome             text NOT NULL CHECK (outcome IN ('ALLOW', 'ASK', 'DENY')),
    reasons             jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(reasons) = 'array'),
    status              text NOT NULL CHECK (status IN ('PENDING', 'APPROVED', 'CREATED', 'RELEASED', 'DECLINED',
                                                        'EXPIRED', 'CANCELLED', 'DENIED', 'FAILED')),
    created_at          timestamptz NOT NULL DEFAULT now(),
    expires_at          timestamptz,
    decided_at          timestamptz,
    approved_by_passkey bytea REFERENCES passkeys (credential_id),
    failure             text CHECK (length(failure) <= 500),
    FOREIGN KEY (owner_id, agent_id) REFERENCES agents (owner_id, id),
    UNIQUE (agent_id, idempotency_key),
    CONSTRAINT requests_denied CHECK ((status = 'DENIED') = (outcome = 'DENY')),
    CONSTRAINT requests_expiry CHECK ((status = 'DENIED') = (expires_at IS NULL)),
    CONSTRAINT requests_failure CHECK ((status = 'FAILED') = (failure IS NOT NULL))
);
CREATE INDEX requests_holding ON requests (owner_id) WHERE status IN ('PENDING', 'APPROVED', 'CREATED');
CREATE INDEX requests_owner_created ON requests (owner_id, created_at);
CREATE INDEX requests_agent_created ON requests (agent_id, created_at);

CREATE TABLE approvals (
    request_id         uuid PRIMARY KEY REFERENCES requests,
    owner_id           uuid NOT NULL REFERENCES owners,
    credential_id      bytea NOT NULL REFERENCES passkeys (credential_id),
    size               text NOT NULL,
    monthly_cents      bigint NOT NULL CHECK (monthly_cents > 0),
    terms              bytea NOT NULL,
    nonce              bytea NOT NULL CHECK (length(nonce) = 16),
    challenge          bytea NOT NULL CHECK (length(challenge) = 32),
    authenticator_data bytea NOT NULL,
    client_data_json   bytea NOT NULL,
    signature          bytea NOT NULL,
    approved_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE resources (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id    uuid NOT NULL UNIQUE REFERENCES requests,
    owner_id      uuid NOT NULL,
    agent_id      uuid NOT NULL,
    name          text NOT NULL,
    kind          text NOT NULL,
    size          text NOT NULL,
    region        text NOT NULL,
    azure_id      text NOT NULL CHECK (azure_id LIKE '/subscriptions/%'),
    monthly_cents bigint NOT NULL CHECK (monthly_cents > 0),
    hourly_micro  bigint NOT NULL CHECK (hourly_micro > 0),
    status        text NOT NULL CHECK (status IN ('CREATING', 'RUNNING', 'RELEASED', 'FAILED')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    running_at    timestamptz,
    released_at   timestamptz,
    lease_until   timestamptz NOT NULL,
    reminded_at   timestamptz,
    FOREIGN KEY (owner_id, agent_id) REFERENCES agents (owner_id, id),
    CONSTRAINT resources_times CHECK ((status IN ('RUNNING', 'RELEASED')) = (running_at IS NOT NULL)
        AND (status = 'RELEASED') = (released_at IS NOT NULL) AND released_at >= running_at)
);
CREATE UNIQUE INDEX resources_live_name ON resources (name) WHERE status IN ('CREATING', 'RUNNING');
CREATE INDEX resources_owner ON resources (owner_id, created_at);
CREATE INDEX resources_running ON resources (lease_until) WHERE status = 'RUNNING';

CREATE TABLE prices (
    region        text NOT NULL,
    kind          text NOT NULL,
    size          text NOT NULL,
    monthly_cents bigint NOT NULL CHECK (monthly_cents > 0),
    hourly_micro  bigint NOT NULL CHECK (hourly_micro > 0),
    source        text NOT NULL CHECK (source IN ('azure', 'approximate')),
    checked_at    timestamptz NOT NULL,
    PRIMARY KEY (region, kind, size)
);

CREATE TABLE events (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id   uuid NOT NULL REFERENCES owners,
    kind       text NOT NULL,
    request_id uuid,
    payload    jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(payload) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX events_owner_kind ON events (owner_id, kind);

CREATE TABLE push_subscriptions (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id   uuid NOT NULL REFERENCES owners ON DELETE CASCADE,
    endpoint   text NOT NULL UNIQUE CHECK (endpoint LIKE 'https://%'),
    p256dh     text NOT NULL,
    auth       text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    last_ok_at timestamptz
);

CREATE TABLE devices (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id     uuid NOT NULL REFERENCES owners ON DELETE CASCADE,
    name         text NOT NULL CHECK (length(name) BETWEEN 1 AND 40),
    token_hash   bytea NOT NULL UNIQUE CHECK (length(token_hash) = 32),
    created_at   timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz
);

CREATE FUNCTION resources_follow() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF NEW.status = 'RUNNING' THEN
        UPDATE requests SET status = 'CREATED' WHERE id = NEW.request_id;
    ELSIF NEW.status = 'RELEASED' THEN
        UPDATE requests SET status = 'RELEASED' WHERE id = NEW.request_id;
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER trg_resources_follow AFTER UPDATE ON resources FOR EACH ROW
    WHEN (NEW.status IS DISTINCT FROM OLD.status) EXECUTE FUNCTION resources_follow();

CREATE FUNCTION events_notify() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    PERFORM pg_notify('allowance', json_build_object('id', NEW.id, 'owner_id', NEW.owner_id, 'kind', NEW.kind,
                                                     'request_id', NEW.request_id, 'payload', NEW.payload)::text);
    RETURN NULL;
END $$;
CREATE TRIGGER trg_events_notify AFTER INSERT ON events FOR EACH ROW EXECUTE FUNCTION events_notify();
GRANT SELECT, INSERT, UPDATE ON owners, agents, requests, resources, prices TO allowance_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON passkeys, sessions, challenges, push_subscriptions, devices TO allowance_app;
GRANT SELECT, INSERT ON approvals, events TO allowance_app;
GRANT SELECT ON alembic_version TO allowance_app;
