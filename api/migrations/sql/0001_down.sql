DROP TABLE IF EXISTS devices, push_subscriptions, events, prices, resources, approvals, requests, agents, challenges,
    sessions, passkeys, owners CASCADE;
DROP FUNCTION IF EXISTS refuse, held_cents, within_rules, requests_guard, request_terms_fixed, request_status,
    approvals_guard, resources_guard, resources_change, resources_follow, read_committed_only, append_only,
    events_notify;
DO $$ BEGIN EXECUTE format('GRANT TEMPORARY ON DATABASE %I TO PUBLIC', current_database()); END $$;
