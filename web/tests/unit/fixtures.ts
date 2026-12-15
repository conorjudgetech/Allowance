import type { Request } from '../../src/api/types'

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
