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

CREATE FUNCTION refuse(code text, message text) RETURNS void LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RAISE EXCEPTION USING ERRCODE = code, MESSAGE = 'refused by the database: ' || message;
END $$;

CREATE FUNCTION held_cents(p_owner uuid, p_agent uuid DEFAULT NULL) RETURNS bigint LANGUAGE sql VOLATILE
SET search_path = pg_catalog, public, pg_temp AS $$
    SELECT coalesce(sum(coalesce(a.monthly_cents, r.monthly_cents)), 0)::bigint
    FROM requests r LEFT JOIN approvals a ON a.request_id = r.id
    WHERE r.owner_id = p_owner AND (p_agent IS NULL OR r.agent_id = p_agent)
      AND (r.status = 'CREATED' OR (r.status IN ('PENDING', 'APPROVED') AND r.expires_at > clock_timestamp()))
$$;

CREATE FUNCTION within_rules(o owners, a agents, p_kind text, p_cents bigint, p_counted bigint) RETURNS void
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF o.frozen_at IS NOT NULL THEN
        PERFORM refuse('AL003', 'every agent is stopped');
    END IF;
    IF a.archived_at IS NOT NULL THEN
        PERFORM refuse('AL010', 'this agent has been removed');
    END IF;
    IF a.paused_at IS NOT NULL THEN
        PERFORM refuse('AL005', 'this agent is paused');
    END IF;
    IF NOT (p_kind = ANY (a.kinds)) THEN
        PERFORM refuse('AL002', format('%s is not a kind this agent may ask for', p_kind));
    END IF;
    IF p_cents > a.per_resource_limit_cents THEN
        PERFORM refuse('AL002', 'this is over the agent''s limit for any one thing');
    END IF;
    IF held_cents(o.id, a.id) - p_counted + p_cents > a.monthly_limit_cents THEN
        PERFORM refuse('AL001', 'this would take the agent over its monthly limit');
    END IF;
    IF held_cents(o.id) - p_counted + p_cents > o.monthly_cap_cents THEN
        PERFORM refuse('AL001', 'this would take the owner over the monthly cap for all agents');
    END IF;
END $$;

-- See also: https://www.postgresql.org/docs/current/plpgsql-trigger.html#PLPGSQL-TRIGGER-EXAMPLE
CREATE FUNCTION requests_guard() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE o owners; a agents;
BEGIN
    IF (NEW.outcome, NEW.status) NOT IN (('ALLOW', 'APPROVED'), ('ASK', 'PENDING'), ('DENY', 'DENIED')) THEN
        PERFORM refuse('AL010', 'a request starts as allowed, waiting for the owner, or refused');
    END IF;
    IF abs(extract(epoch FROM NEW.created_at - clock_timestamp())) > 60 THEN
        PERFORM refuse('AL006', 'a request is dated when it is made');
    END IF;
    IF NEW.expires_at > NEW.created_at + interval '10 minutes' THEN
        PERFORM refuse('AL006', 'a request waits ten minutes at most');
    END IF;
    IF NEW.approved_by_passkey IS NOT NULL OR NEW.failure IS NOT NULL THEN
        PERFORM refuse('AL010', 'a request starts with no approval and no failure');
    END IF;
    IF NEW.status = 'DENIED' THEN
        RETURN NEW;
    END IF;
    SELECT * INTO o FROM owners WHERE id = NEW.owner_id FOR UPDATE;
    SELECT * INTO a FROM agents WHERE id = NEW.agent_id;
    IF NEW.status = 'APPROVED' AND NEW.monthly_cents > a.ask_above_cents THEN
        PERFORM refuse('AL004', 'above the ask-first amount, only the owner can approve');
    END IF;
    PERFORM within_rules(o, a, NEW.kind, NEW.monthly_cents, 0);
    RETURN NEW;
END $$;
CREATE TRIGGER trg_requests_guard BEFORE INSERT ON requests FOR EACH ROW EXECUTE FUNCTION requests_guard();

CREATE FUNCTION request_terms_fixed() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF (NEW.id, NEW.owner_id, NEW.agent_id, NEW.idempotency_key, NEW.kind, NEW.size, NEW.region, NEW.name,
        NEW.monthly_cents, NEW.currency, NEW.reason, NEW.outcome, NEW.reasons, NEW.created_at)
       IS DISTINCT FROM
       (OLD.id, OLD.owner_id, OLD.agent_id, OLD.idempotency_key, OLD.kind, OLD.size, OLD.region, OLD.name,
        OLD.monthly_cents, OLD.currency, OLD.reason, OLD.outcome, OLD.reasons, OLD.created_at) THEN
        PERFORM refuse('AL004', 'what was asked for never changes (kind, size, name, price and the rest)');
    END IF;
    IF NEW.approved_by_passkey IS DISTINCT FROM OLD.approved_by_passkey
       AND NOT (OLD.status = 'PENDING' AND NEW.status = 'APPROVED') THEN
        PERFORM refuse('AL004', 'the approving passkey is written once, when the owner approves');
    END IF;
    IF NEW.failure IS DISTINCT FROM OLD.failure AND NOT (OLD.status <> 'FAILED' AND NEW.status = 'FAILED') THEN
        PERFORM refuse('AL006', 'why a request failed is written once, when it fails');
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER trg_request_terms_fixed BEFORE UPDATE ON requests FOR EACH ROW EXECUTE FUNCTION request_terms_fixed();

CREATE FUNCTION request_status() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE o owners; a agents; ap approvals;
BEGIN
    IF NEW.expires_at IS DISTINCT FROM OLD.expires_at
       AND NOT coalesce(NEW.expires_at <= OLD.expires_at
                        OR (OLD.status = 'PENDING' AND NEW.status = 'APPROVED'
                            AND NEW.expires_at <= clock_timestamp() + interval '11 minutes'), false) THEN
        PERFORM refuse('AL006', 'a request''s time can only run out sooner');
    END IF;
    IF NEW.status = OLD.status THEN
        RETURN NEW;
    END IF;
    IF NOT ((OLD.status = 'PENDING' AND NEW.status IN ('APPROVED', 'DECLINED', 'EXPIRED', 'CANCELLED'))
            OR (OLD.status = 'APPROVED' AND NEW.status IN ('CREATED', 'FAILED', 'EXPIRED', 'CANCELLED'))
            OR (OLD.status = 'CREATED' AND NEW.status = 'RELEASED')) THEN
        PERFORM refuse('AL006', format('once %s, a request can never become %s', lower(OLD.status), lower(NEW.status)));
    END IF;
    IF NEW.status = 'APPROVED' THEN
        SELECT * INTO ap FROM approvals WHERE request_id = NEW.id;
        IF ap.request_id IS NULL OR NEW.approved_by_passkey IS DISTINCT FROM ap.credential_id THEN
            PERFORM refuse('AL004', 'a request is approved only with the owner''s signed approval');
        END IF;
        SELECT * INTO o FROM owners WHERE id = NEW.owner_id FOR UPDATE;
        SELECT * INTO a FROM agents WHERE id = NEW.agent_id;
        IF clock_timestamp() >= OLD.expires_at THEN
            PERFORM refuse('AL006', 'this request expired before it was approved');
        END IF;
        PERFORM within_rules(o, a, NEW.kind, ap.monthly_cents, ap.monthly_cents);
    ELSIF NEW.status = 'CREATED'
          AND NOT EXISTS (SELECT FROM resources WHERE request_id = NEW.id AND status = 'RUNNING') THEN
        PERFORM refuse('AL007', 'a request is created only when its resource runs');
    ELSIF NEW.status = 'RELEASED'
          AND NOT EXISTS (SELECT FROM resources WHERE request_id = NEW.id AND status = 'RELEASED') THEN
        PERFORM refuse('AL007', 'a request is released only when its resource is deleted');
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER trg_request_status BEFORE UPDATE ON requests FOR EACH ROW EXECUTE FUNCTION request_status();

CREATE FUNCTION approvals_guard() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE o owners; r requests; t jsonb;
BEGIN
    SELECT * INTO o FROM owners WHERE id = NEW.owner_id FOR UPDATE;
    SELECT * INTO r FROM requests WHERE id = NEW.request_id;
    IF r.owner_id IS DISTINCT FROM NEW.owner_id THEN
        PERFORM refuse('AL004', 'only the request''s own owner can approve it');
    END IF;
    IF NOT EXISTS (SELECT FROM passkeys WHERE credential_id = NEW.credential_id AND owner_id = NEW.owner_id) THEN
        PERFORM refuse('AL004', 'only one of the owner''s own passkeys can approve');
    END IF;
    IF o.frozen_at IS NOT NULL THEN
        PERFORM refuse('AL003', 'every agent is stopped');
    END IF;
    IF r.status <> 'PENDING' THEN
        PERFORM refuse('AL006', 'only a request waiting for the owner can be approved');
    END IF;
    IF clock_timestamp() >= r.expires_at THEN
        PERFORM refuse('AL006', 'this request expired before it was approved');
    END IF;
    IF NEW.challenge <> sha256(NEW.terms || NEW.nonce) THEN
        PERFORM refuse('AL004', 'the approval does not match the terms that were signed');
    END IF;
    IF convert_from(NEW.client_data_json, 'UTF8')::jsonb ->> 'challenge'
       IS DISTINCT FROM rtrim(translate(encode(NEW.challenge, 'base64'), '+/', '-_'), '=') THEN
        PERFORM refuse('AL004', 'the passkey signed a different challenge');
    END IF;
    t := convert_from(NEW.terms, 'UTF8')::jsonb;
    IF (t ->> 'request', t ->> 'agent', t ->> 'kind', t ->> 'region', t ->> 'name', t ->> 'size',
        (t ->> 'monthly_cents')::bigint)
       IS DISTINCT FROM (r.id::text, r.agent_id::text, r.kind, r.region, r.name, r.size, r.monthly_cents) THEN
        PERFORM refuse('AL004', 'the signed terms are not this request''s');
    END IF;
    IF NOT t -> 'choices' @> jsonb_build_array(jsonb_build_object('size', NEW.size, 'monthly_cents', NEW.monthly_cents))
    THEN
        PERFORM refuse('AL004', 'the owner did not sign for this size at this price');
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER trg_approvals_guard BEFORE INSERT ON approvals FOR EACH ROW EXECUTE FUNCTION approvals_guard();

CREATE FUNCTION resources_guard() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE o owners; a agents; r requests; approved_size text; approved_cents bigint;
BEGIN
    IF NEW.status <> 'CREATING' OR NEW.reminded_at IS NOT NULL THEN
        PERFORM refuse('AL007', 'a resource starts as being created');
    END IF;
    SELECT * INTO o FROM owners WHERE id = NEW.owner_id FOR UPDATE;
    SELECT * INTO r FROM requests WHERE id = NEW.request_id;
    SELECT * INTO a FROM agents WHERE id = r.agent_id;
    IF r.status IS DISTINCT FROM 'APPROVED' OR clock_timestamp() >= r.expires_at THEN
        PERFORM refuse('AL006', 'a resource is created only for an approved request, in time');
    END IF;
    SELECT size, monthly_cents INTO approved_size, approved_cents FROM approvals WHERE request_id = r.id;
    IF NOT FOUND THEN
        approved_size := r.size;
        approved_cents := r.monthly_cents;
    END IF;
    IF (NEW.owner_id, NEW.agent_id, NEW.name, NEW.kind, NEW.region, NEW.size, NEW.monthly_cents)
       IS DISTINCT FROM (r.owner_id, r.agent_id, r.name, r.kind, r.region, approved_size, approved_cents) THEN
        PERFORM refuse('AL007', 'a resource must be exactly what was approved');
    END IF;
    IF r.outcome = 'ALLOW' AND approved_cents > a.ask_above_cents THEN
        PERFORM refuse('AL004', 'above the ask-first amount as it is now, and the owner has not approved it');
    END IF;
    PERFORM within_rules(o, a, r.kind, approved_cents, approved_cents);
    RETURN NEW;
END $$;
CREATE TRIGGER trg_resources_guard BEFORE INSERT ON resources FOR EACH ROW EXECUTE FUNCTION resources_guard();

CREATE FUNCTION resources_change() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE o owners; a agents; r requests;
BEGIN
    IF (NEW.id, NEW.request_id, NEW.owner_id, NEW.agent_id, NEW.name, NEW.kind, NEW.size, NEW.region, NEW.azure_id,
        NEW.monthly_cents, NEW.hourly_micro, NEW.created_at)
       IS DISTINCT FROM
       (OLD.id, OLD.request_id, OLD.owner_id, OLD.agent_id, OLD.name, OLD.kind, OLD.size, OLD.region, OLD.azure_id,
        OLD.monthly_cents, OLD.hourly_micro, OLD.created_at) THEN
        PERFORM refuse('AL007', 'what was created never changes');
    END IF;
    IF NEW.status <> OLD.status AND NOT ((OLD.status = 'CREATING' AND NEW.status IN ('RUNNING', 'FAILED'))
                                         OR (OLD.status = 'RUNNING' AND NEW.status = 'RELEASED')) THEN
        PERFORM refuse('AL006', format('once %s, a resource can never become %s', lower(OLD.status), lower(NEW.status)));
    END IF;
    IF (OLD.running_at IS NOT NULL AND NEW.running_at IS DISTINCT FROM OLD.running_at)
       OR (OLD.released_at IS NOT NULL AND NEW.released_at IS DISTINCT FROM OLD.released_at) THEN
        PERFORM refuse('AL006', 'when it started running, or was deleted, never changes');
    END IF;
    IF NEW.lease_until IS DISTINCT FROM OLD.lease_until AND NEW.status <> 'RUNNING' THEN
        PERFORM refuse('AL006', 'only a running resource can be kept');
    END IF;
    IF NEW.status = 'RUNNING' AND (OLD.status = 'CREATING' OR NEW.lease_until IS DISTINCT FROM OLD.lease_until) THEN
        SELECT * INTO o FROM owners WHERE id = NEW.owner_id FOR UPDATE;
        IF o.frozen_at IS NOT NULL THEN
            PERFORM refuse('AL003', 'every agent is stopped');
        END IF;
        IF NEW.lease_until > clock_timestamp() + interval '90 days' THEN
            PERFORM refuse('AL006', 'a resource is kept for 90 days at most at a time');
        END IF;
    END IF;
    IF NEW.status = 'RUNNING' AND OLD.status = 'CREATING' THEN
        SELECT * INTO r FROM requests WHERE id = NEW.request_id;
        SELECT * INTO a FROM agents WHERE id = NEW.agent_id;
        IF r.status IS DISTINCT FROM 'APPROVED' OR clock_timestamp() >= r.expires_at THEN
            PERFORM refuse('AL006', 'this request expired, or ended, before it was created');
        END IF;
        IF r.outcome = 'ALLOW' AND NEW.monthly_cents > a.ask_above_cents THEN
            PERFORM refuse('AL004', 'above the ask-first amount as it is now, and the owner has not approved it');
        END IF;
        PERFORM within_rules(o, a, NEW.kind, NEW.monthly_cents, NEW.monthly_cents);
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER trg_resources_change BEFORE UPDATE ON resources FOR EACH ROW EXECUTE FUNCTION resources_change();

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

CREATE FUNCTION read_committed_only() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
AS $$
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        PERFORM refuse('AL009', 'requests and resources are written at READ COMMITTED only, so every sum is current');
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER trg_a_read_committed BEFORE INSERT OR UPDATE ON requests FOR EACH ROW
    EXECUTE FUNCTION read_committed_only();
CREATE TRIGGER trg_a_read_committed BEFORE INSERT ON approvals FOR EACH ROW EXECUTE FUNCTION read_committed_only();
CREATE TRIGGER trg_a_read_committed BEFORE INSERT OR UPDATE ON resources FOR EACH ROW
    EXECUTE FUNCTION read_committed_only();

CREATE FUNCTION append_only() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    PERFORM refuse('AL008', TG_TABLE_NAME || ' rows are append-only: never changed, never deleted');
    RETURN NULL;
END $$;
CREATE TRIGGER trg_append_only BEFORE UPDATE OR DELETE ON approvals FOR EACH ROW EXECUTE FUNCTION append_only();
CREATE TRIGGER trg_append_only BEFORE UPDATE OR DELETE ON events FOR EACH ROW EXECUTE FUNCTION append_only();

CREATE FUNCTION events_notify() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    PERFORM pg_notify('allowance', json_build_object('id', NEW.id, 'owner_id', NEW.owner_id, 'kind', NEW.kind,
                                                     'request_id', NEW.request_id, 'payload', NEW.payload)::text);
    RETURN NULL;
END $$;
CREATE TRIGGER trg_events_notify AFTER INSERT ON events FOR EACH ROW EXECUTE FUNCTION events_notify();

DO $$ BEGIN EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC', current_database()); END $$;
GRANT SELECT, INSERT, UPDATE ON owners, agents, requests, resources, prices TO allowance_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON passkeys, sessions, challenges, push_subscriptions, devices TO allowance_app;
GRANT SELECT, INSERT ON approvals, events TO allowance_app;
GRANT SELECT ON alembic_version TO allowance_app;
