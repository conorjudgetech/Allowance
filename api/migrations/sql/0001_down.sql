DROP TABLE IF EXISTS events, prices, resources, approvals, requests, agents, challenges, sessions, passkeys,
    owners CASCADE;
DROP FUNCTION IF EXISTS resources_follow, events_notify;
