import type { Agent, Request, Resource, Rules, Spending } from '../../src/api/types'

export const rules: Rules = {
  monthly_limit_cents: 5000,
  per_resource_limit_cents: 2000,
  ask_above_cents: 1000,
  kinds: ['server', 'database'],
  lease_days: 7,
  max_per_hour: 10,
}

export const agent = (over: Partial<Agent> = {}): Agent => ({
  id: 'agt-1',
  name: 'Claude Code',
  paused: false,
  paused_reason: null,
  rules,
  created_at: '2026-12-01T09:00:00Z',
  ...over,
})

export const request = (over: Partial<Request> = {}): Request => ({
  id: 'req-0404',
  agent_id: 'agt-1',
  agent_name: 'Claude Code',
  kind: 'database',
  size: 'S0',
  size_label: 'Database',
  region: 'swedencentral',
  name: 'staging-db',
  monthly_cents: 1342,
  reason: 'for the staging copy of the app',
  outcome: 'ASK',
  status: 'PENDING',
  reasons: [
    {
      code: 'ASK_ABOVE',
      message: 'Requests over €10 a month need your approval.',
    },
  ],
  created_at: '2026-12-13T14:28:00Z',
  expires_at: '2026-12-13T14:38:00Z',
  decided_at: null,
  resource_id: null,
  ...over,
})

export const resource = (over: Partial<Resource> = {}): Resource => ({
  id: 'res-0405',
  request_id: 'req-0402',
  agent_id: 'agt-1',
  agent_name: 'Claude Code',
  name: 'staging-web',
  kind: 'server',
  size: 'B1',
  size_label: 'Small server',
  region: 'swedencentral',
  monthly_cents: 1197,
  status: 'RUNNING',
  created_at: '2026-12-13T12:31:00Z',
  released_at: null,
  lease_until: '2026-12-20T12:31:00Z',
  cost_so_far_cents: 3,
  ...over,
})

export const spending = (over: Partial<Spending> = {}): Spending => ({
  month: '2026-12',
  spent_cents: 106,
  running_monthly_cents: 1197,
  cap_cents: 10000,
  credit_cents: 13000,
  month_end_forecast_cents: 830,
  credit_runs_out_on: null,
  per_agent: [{ agent_id: 'agt-1', name: 'Claude Code', spent_cents: 106, running_monthly_cents: 1197 }],
  days: [{ date: '2026-12-13', spent_cents: 3 }],
  ...over,
})
