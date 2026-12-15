DROP TABLE IF EXISTS devices, push_subscriptions, events, prices, resources, approvals, requests, agents, challenges,
    sessions, passkeys, owners CASCADE;
DROP FUNCTION IF EXISTS refuse, held_cents, within_rules, requests_guard, request_terms_fixed, request_status,
    approvals_guard, resources_follow, events_notify;
