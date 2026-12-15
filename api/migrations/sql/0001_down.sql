DROP TABLE IF EXISTS devices, push_subscriptions, events, prices, resources, approvals, requests, agents, challenges,
    sessions, passkeys, owners CASCADE;
DROP FUNCTION IF EXISTS resources_follow, events_notify;
