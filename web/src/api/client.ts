import type {
  Agent,
  AgentKey,
  Assertion,
  CeremonyOptions,
  Context,
  Device,
  DeviceToken,
  Me,
  Owner,
  Problem,
  RegisterOptions,
  Request,
  Resource,
  Rules,
  Size,
  Spending,
} from './types'

export const API_URL = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

export class ApiError extends Error {
  readonly status: number
  readonly problem: Problem
  constructor(status: number, problem: Problem) {
    super(problem.message)
    this.status = status
    this.problem = problem
  }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await fetch(API_URL + path, {
      method,
      credentials: 'include',
      headers: body === undefined ? {} : { 'content-type': 'application/json' },
      body: body === undefined ? null : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, { code: 'OFFLINE', message: 'Allowance cannot be reached. Check the connection.' })
  }
  if (res.status === 204) return undefined as T
  const data: unknown = await res.json().catch(() => null)
  if (res.ok) return data as T
  const problem = data && typeof data === 'object' && 'message' in data ? (data as Problem) : null
  throw new ApiError(res.status, problem ?? { code: `HTTP_${res.status}`, message: 'Something went wrong.' })
}

const list = <T>(path: string) =>
  call<T[] | { items: T[] }>('GET', path).then((x) => (Array.isArray(x) ? x : x.items))

export const rulesOf = (r: Rules): Rules => ({
  monthly_limit_cents: r.monthly_limit_cents,
  per_resource_limit_cents: r.per_resource_limit_cents,
  ask_above_cents: r.ask_above_cents,
  kinds: r.kinds,
  lease_days: r.lease_days,
  max_per_hour: r.max_per_hour,
})

export const api = {
  me: () => call<Me>('GET', '/v1/me'),
  registerOptions: (display_name: string) =>
    call<RegisterOptions>('POST', '/v1/auth/register/options', { display_name }),
  registerVerify: (credential: unknown) => call<Me>('POST', '/v1/auth/register/verify', { credential }),
  loginOptions: () => call<CeremonyOptions>('POST', '/v1/auth/login/options'),
  loginVerify: (credential: unknown) => call<Me>('POST', '/v1/auth/login/verify', { credential }),
  stepUpOptions: () => call<CeremonyOptions>('POST', '/v1/auth/step-up/options'),
  signOut: () => call<void>('POST', '/v1/auth/logout'),

  owner: () => call<Owner>('GET', '/v1/owner'),
  setCap: (monthly_cap_cents: number, assertion?: Assertion) =>
    call<Owner>('PATCH', '/v1/owner', { monthly_cap_cents, assertion }),
  stop: (frozen: boolean, assertion?: Assertion) =>
    call<Owner>('PUT', '/v1/owner/freeze', { frozen, assertion }),

  agents: () => list<Agent>('/v1/agents'),
  addAgent: (name: string, rules: Rules, assertion?: Assertion) =>
    call<Agent | { agent: Agent }>('POST', '/v1/agents', { name, rules: rulesOf(rules), assertion }).then(
      (a) => ('agent' in a ? a.agent : a),
    ),
  removeAgent: (id: string) => call<void>('DELETE', `/v1/agents/${id}`),
  newKey: (id: string) => call<AgentKey>('POST', `/v1/agents/${id}/token`),
  putRules: (id: string, rules: Rules, assertion?: Assertion) =>
    call<Rules>('PUT', `/v1/agents/${id}/rules`, { ...rulesOf(rules), assertion }),
  resume: (id: string, assertion: Assertion) => call<Agent>('POST', `/v1/agents/${id}/resume`, { assertion }),

  requests: () => list<Request>('/v1/requests'),
  request: (id: string) => call<Request>('GET', `/v1/requests/${id}`),
  context: (id: string) => call<Context>('GET', `/v1/requests/${id}/context`),
  approvalOptions: (id: string) => call<CeremonyOptions>('POST', `/v1/requests/${id}/approval/options`),
  approve: (id: string, assertion: Assertion, size?: string) =>
    call<Request>('POST', `/v1/requests/${id}/approval`, { assertion, size }),
  decline: (id: string) => call<Request>('POST', `/v1/requests/${id}/decline`),

  resources: () => list<Resource>('/v1/resources'),
  keep: (id: string) => call<Resource>('POST', `/v1/resources/${id}/keep`),
  letGo: (id: string) => call<Resource>('POST', `/v1/resources/${id}/release`),

  spending: () => call<Spending>('GET', '/v1/spending'),
  catalogue: () => list<Size>('/v1/catalogue'),

  devices: () => list<Device>('/v1/devices'),
  addDevice: (name: string) => call<DeviceToken>('POST', '/v1/devices', { name }),
  removeDevice: (id: string) => call<void>('DELETE', `/v1/devices/${id}`),

  vapidKey: () => call<{ key: string | null }>('GET', '/v1/push/vapid-public-key'),
  subscribePush: ({ endpoint, keys }: PushSubscriptionJSON) =>
    call<unknown>('POST', '/v1/push-subscriptions', { endpoint, keys }),
}
