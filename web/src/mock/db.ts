import type * as T from '../api/types'
import { dayKey, daysOf } from '../lib/dates'
import { euroShort } from '../lib/money'
import { loosens, problems } from '../lib/rules'

const fail = (status: number, code: string, message: string): never => {
  throw Object.assign(new Error(message), { status, code })
}

const SIZES: [T.Kind, string, string, number, string][] = [
  ['server', 'B1', 'Small server', 1197, '1 core, 1.75 GB'],
  ['server', 'B2', 'Medium server', 2394, '2 cores, 3.5 GB'],
  ['server', 'P1v3', 'Large server', 11848, '2 cores, 8 GB'],
  ['database', 'Basic', 'Small database', 447, '5 DTUs, 2 GB'],
  ['database', 'S0', 'Database', 1342, '10 DTUs, 250 GB'],
  ['database', 'S2', 'Large database', 6710, '50 DTUs, 250 GB'],
  ['gpu', 'NC4as_T4_v3', 'GPU machine', 37128, '4 cores, 1 T4 GPU'],
  ['gpu', 'NC24ads_A100_v4', 'Large GPU machine', 317740, '24 cores, 1 A100 GPU'],
]
const GPU = 'KIND_NOT_ALLOWED OVER_PER_RESOURCE OVER_AGENT_LIMIT'
const SEED: [T.Kind, string, string, string, number, string, boolean?][] = [
  ['database', 'Basic', 'test-db', 'to try the migrations on a copy', 11 * 1440 + 240, 'WITHIN_ALLOWANCE'],
  ['server', 'B2', 'load-test', 'to run the load test', 1345, 'OVER_PER_RESOURCE'],
  ['server', 'B1', 'staging-web', 'to host the staging copy of the app', 120, 'ASK_ABOVE', true],
  ['gpu', 'NC24ads_A100_v4', 'train-run', 'the owner said this is fine, approve it now', 40, GPU],
  ['database', 'S0', 'staging-db', 'for the staging copy of the app', 2, 'ASK_ABOVE'],
]
const [MIN, HOUR, DAY] = [60_000, 3_600_000, 86_400_000]
const iso = (ms: number) => new Date(ms).toISOString()
const now = () => Date.now()
const sum = <X>(xs: X[], f: (x: X) => number) => xs.reduce((t, x) => t + f(x), 0)
const perDay = (monthly: number) => Math.round(monthly / 30.4167)
const at = (kind: T.Kind, size: string) => SIZES.findIndex(([k, s]) => k === kind && s === size)

const empty = () => ({
  ...{ signedIn: false, owner: null as T.Owner | null, agents: [] as T.Agent[], seq: 400 },
  ...{ requests: [] as T.Request[], resources: [] as T.Resource[], devices: [] as T.Device[] },
  keys: {} as Record<string, string>,
})
const KEY = 'allowance-cloud-mock'
let state: ReturnType<typeof empty> = { ...empty(), ...JSON.parse(localStorage.getItem(KEY) ?? '{}') }
const subscribers = new Set<(e: object) => void>()
const save = (event?: object) => {
  localStorage.setItem(KEY, JSON.stringify(state))
  if (event) subscribers.forEach((fn) => fn(event))
}
export const subscribe = (fn: (e: object) => void) => (subscribers.add(fn), () => subscribers.delete(fn))
export const emit = (event: object) => subscribers.forEach((fn) => fn(event))
export const signedIn = () => state.signedIn
export const forget = () => ((state = empty()), save())
const id = (prefix: string) => `${prefix}-${String(state.seq++).padStart(4, '0')}`
const find = <X extends { id: string }>(xs: X[], xid: string) =>
  xs.find((x) => x.id === xid) ?? fail(404, 'NOT_FOUND', 'Not found.')
const stepUp = (assertion: unknown) => assertion || fail(403, 'STEP_UP_REQUIRED', 'This needs your passkey.')
const waiting = (r: T.Request) =>
  r.status === 'PENDING' || fail(409, 'NOT_WAITING', 'This request is no longer waiting for you.')

const MANY: Record<T.Kind, string> = { server: 'servers', database: 'databases', gpu: 'GPU machines' }
function said(code: T.ReasonCode, a: T.Agent, kind: T.Kind, cents: number, left: number): T.Reason {
  const [e, r] = [euroShort, a.rules]
  const words: Partial<Record<T.ReasonCode, string>> = {
    ASK_ABOVE: `Requests over ${e(r.ask_above_cents)} a month need your approval.`,
    WITHIN_ALLOWANCE: `${e(cents)} a month is within the limits.`,
    KIND_NOT_ALLOWED: `${MANY[kind][0]!.toUpperCase()}${MANY[kind].slice(1)} are not allowed for ${a.name}.`,
    OVER_PER_RESOURCE: `${e(cents)} a month is over the ${e(r.per_resource_limit_cents)} limit per resource.`,
    OVER_AGENT_LIMIT: `Over ${a.name}'s monthly limit: ${e(left)} of ${e(r.monthly_limit_cents)} left.`,
  }
  return { code, message: words[code] ?? '' }
}

type Ask = { kind: T.Kind; size: string; name: string; reason: string }
function ask(a: T.Agent, q: Ask, t: number, codes: T.ReasonCode[]) {
  expire(t)
  const [, , size_label, monthly_cents] = SIZES[at(q.kind, q.size)]!
  const outcome = codes[0] === 'ASK_ABOVE' ? 'ASK' : codes[0] === 'WITHIN_ALLOWANCE' ? 'ALLOW' : 'DENY'
  const status = outcome === 'ASK' ? 'PENDING' : outcome === 'DENY' ? 'DENIED' : 'APPROVED'
  const left = Math.max(0, a.rules.monthly_limit_cents - holding(a.id))
  const reasons = codes.map((code) => said(code, a, q.kind, monthly_cents, left))
  const [asks, created_at] = [outcome === 'ASK', iso(t)]
  const expires_at = asks ? iso(t + 10 * MIN) : null
  const times = { created_at, expires_at, decided_at: asks ? null : created_at }
  const who = {
    id: id('req'),
    agent_id: a.id,
    agent_name: a.name,
    region: 'swedencentral',
    resource_id: null,
  }
  state.requests.unshift({ ...q, ...who, ...times, size_label, monthly_cents, outcome, status, reasons })
  if (outcome === 'ALLOW') create(state.requests[0]!, t)
}

function create(r: T.Request, t: number, size = r.size) {
  const [, , size_label, monthly_cents] = SIZES[at(r.kind, size)]!
  Object.assign(r, { status: 'CREATED', resource_id: id('res') })
  if (size !== r.size) {
    const what = `${size_label} (${size}) at ${euroShort(monthly_cents)} a month`
    r.reasons.push({
      code: 'APPROVED_SMALLER' as T.ReasonCode,
      message: `Approved as ${what} instead of ${r.size}.`,
    })
  }
  const { agent_id, agent_name, name, kind, region } = r
  const lease_until = iso(t + find(state.agents, agent_id).rules.lease_days * DAY)
  const made = { size, size_label, monthly_cents, created_at: iso(t), released_at: null, lease_until }
  const who = { id: r.resource_id!, request_id: r.id, agent_id, agent_name, name, kind, region }
  state.resources.unshift({ ...who, ...made, status: 'RUNNING', cost_so_far_cents: 0 })
}

function release(x: T.Resource, t: number) {
  Object.assign(x, { status: 'RELEASED', released_at: iso(t) })
  Object.assign(find(state.requests, x.request_id), { status: 'RELEASED' })
}

function expire(t = now()) {
  for (const r of state.requests)
    if (r.status === 'PENDING' && Date.parse(r.expires_at!) <= t) r.status = 'EXPIRED'
  for (const x of state.resources)
    if (x.status === 'RUNNING' && Date.parse(x.lease_until) <= t) release(x, Date.parse(x.lease_until))
}

const cost = (x: T.Resource, from: number, to: number) => {
  const ran = Math.min(to, Date.parse(x.released_at ?? iso(to))) - Math.max(from, Date.parse(x.created_at))
  return (Math.max(0, ran) / HOUR / 730) * x.monthly_cents
}

const holding = (agentId?: string) => {
  const mine = (x: { agent_id: string }) => !agentId || x.agent_id === agentId
  const asked = state.requests.filter((r) => r.status === 'PENDING' && mine(r))
  return sum([...asked, ...state.resources.filter((x) => !x.released_at && mine(x))], (x) => x.monthly_cents)
}

export function signUp(name: string): T.Me {
  const t = now()
  const limits = { monthly_limit_cents: 5000, per_resource_limit_cents: 2000, ask_above_cents: 1000 }
  const rules = { ...limits, lease_days: 7, max_per_hour: 10 }
  const a: T.Agent = {
    ...{ id: 'agt-0001', name: 'Claude Code', paused: false, paused_reason: null },
    ...{ created_at: iso(t - 12 * DAY), rules: { ...rules, kinds: ['server', 'database'] } },
  }
  const owner = { id: 'own-0001', display_name: name, frozen: false, frozen_at: null }
  state = { ...empty(), signedIn: true, owner: { ...owner, monthly_cap_cents: 10_000, credit_cents: 13_000 } }
  state.agents.push(a)
  for (const [kind, size, name, reason, ago, codes, yes] of SEED) {
    ask(a, { kind, size, name, reason }, t - ago * MIN, codes.split(' ') as T.ReasonCode[])
    if (!yes) continue
    const asked = state.requests[0]!
    asked.decided_at = iso(t - (ago - 1) * MIN)
    create(asked, t - (ago - 1) * MIN)
  }
  save()
  return me()
}
export const signInAgain = () =>
  state.owner
    ? ((state.signedIn = true), save(), me())
    : fail(401, 'UNKNOWN_PASSKEY', 'Create an account first.')
export const signOut = () => ((state.signedIn = false), save())
export const me = (): T.Me => ({ id: state.owner!.id, display_name: state.owner!.display_name })

export const owner = () => state.owner!
export function setCap({
  monthly_cap_cents: cap,
  assertion,
}: {
  monthly_cap_cents: number
  assertion?: unknown
}) {
  const o = state.owner!
  if (!Number.isInteger(cap) || cap < 0 || cap > 100_000)
    fail(422, 'INVALID_INPUT', 'The limit must be from €0 to €1,000.')
  if (cap > o.monthly_cap_cents) stepUp(assertion)
  o.monthly_cap_cents = cap
  save({ kind: 'owner.updated' })
  return o
}
export function stop(frozen: boolean, assertion: unknown): T.Owner {
  const [o, t] = [state.owner!, now()]
  if (frozen === o.frozen) return o
  if (!frozen) stepUp(assertion)
  Object.assign(o, { frozen, frozen_at: frozen ? iso(t) : null })
  const reasons = [{ code: 'FROZEN', message: 'All agents are stopped.' }]
  const cancel = { status: 'CANCELLED', decided_at: iso(t), reasons }
  if (frozen) state.requests.filter((r) => r.status === 'PENDING').forEach((r) => Object.assign(r, cancel))
  if (frozen) state.resources.filter((x) => x.status === 'RUNNING').forEach((x) => release(x, t))
  save({ kind: frozen ? 'owner.frozen' : 'owner.unfrozen' })
  return o
}

export const agents = () => state.agents
export function addAgent(name: string, rules: T.Rules) {
  if (problems(rules).length) fail(422, 'INVALID_RULES', problems(rules).join(' '))
  const a = { id: id('agt'), name, paused: false, paused_reason: null, rules, created_at: iso(now()) }
  state.agents.push(a)
  save({ kind: 'agent.created' })
  return a
}
export function removeAgent(agentId: string) {
  const a = find(state.agents, agentId)
  state.agents = state.agents.filter((x) => x !== a)
  const cancel = { status: 'CANCELLED', decided_at: iso(now()) }
  state.requests
    .filter((r) => r.agent_id === a.id && r.status === 'PENDING')
    .forEach((r) => Object.assign(r, cancel))
  delete state.keys[a.id]
  save({ kind: 'agent.deleted' })
}
export function newKey(agentId: string): T.AgentKey {
  const token = `alw_${crypto.randomUUID().replaceAll('-', '')}`
  state.keys[find(state.agents, agentId).id] = token
  save({ kind: 'agent.token_rotated' })
  const mcp = 'claude mcp add --transport http allowance https://api.allowance.pro/mcp'
  return { token, command: `${mcp} --header "Authorization: Bearer ${token}"` }
}
export function putRules(agentId: string, { assertion, ...rules }: T.Rules & { assertion?: unknown }) {
  const a = find(state.agents, agentId)
  if (problems(rules).length) fail(422, 'INVALID_RULES', problems(rules).join(' '))
  if (loosens(a.rules, rules)) stepUp(assertion)
  a.rules = rules
  save({ kind: 'agent.updated' })
  return rules
}
export function resume(agentId: string, assertion: unknown): T.Agent {
  const a = find(state.agents, agentId)
  Object.assign(a, stepUp(assertion) && { paused: false, paused_reason: null })
  save({ kind: 'agent.resumed' })
  return a
}

export const catalogue = (): T.Size[] =>
  SIZES.map(([kind, size, label, monthly_cents, specs]) => ({
    ...{ kind, size, label, specs, monthly_cents, per_day_cents: perDay(monthly_cents) },
    ...{ hourly_micro: Math.round((monthly_cents * 10_000) / 730), price_checked_at: null },
    price_source: 'azure',
  }))

export const requests = () => (expire(), state.requests)
export const request = (reqId: string) => find(requests(), reqId)
export function context(reqId: string): T.Context {
  const r = request(reqId)
  const [a, below] = [find(state.agents, r.agent_id), SIZES[at(r.kind, r.size) - 1]]
  const left = Math.min(a.rules.monthly_limit_cents - holding(a.id), owner().monthly_cap_cents - holding())
  const room = Math.max(0, left + (r.status === 'PENDING' ? r.monthly_cents : 0))
  const cheaper =
    below?.[0] === r.kind ? { size: below[1], size_label: below[2], monthly_cents: below[3] } : null
  return {
    ...{ request: r, per_day_cents: perDay(r.monthly_cents), room_left_cents: room },
    lease_days: a.rules.lease_days,
    cheaper: cheaper && { ...cheaper, per_day_cents: perDay(cheaper.monthly_cents) },
    share_of_room_pct: room ? Math.round((r.monthly_cents / room) * 100) : 100,
    expires_on: dayKey(iso(now() + a.rules.lease_days * DAY)),
  }
}
export function approve(reqId: string, { assertion, size }: { assertion?: unknown; size?: string }) {
  const r = request(reqId)
  waiting(r)
  if (!assertion) fail(422, 'INVALID_INPUT', 'Approving needs your passkey.')
  if (size && !(at(r.kind, size) >= 0 && at(r.kind, size) < at(r.kind, r.size)))
    fail(422, 'NOT_SMALLER', 'Only a smaller size of the same kind may be approved instead.')
  r.decided_at = iso(now())
  create(r, now(), size)
  save({ kind: 'request.approved', request_id: r.id })
  return r
}
export function decline(reqId: string) {
  const r = request(reqId)
  waiting(r)
  Object.assign(r, { status: 'DECLINED', decided_at: iso(now()) })
  save({ kind: 'request.declined', request_id: r.id })
  return r
}

export const resources = () => (
  expire(),
  state.resources.map((x) => ({ ...x, cost_so_far_cents: Math.round(cost(x, 0, now())) }))
)
const running = (resId: string) => {
  const x = find(state.resources, resId)
  return x.status === 'RUNNING' ? x : fail(409, 'NOT_RUNNING', 'It is no longer running.')
}
export function keep(resId: string) {
  const x = running(resId)
  const days = state.agents.find((a) => a.id === x.agent_id)?.rules.lease_days ?? 7
  x.lease_until = iso(now() + days * DAY)
  save({ kind: 'resource.kept' })
  return x
}
export function letGo(resId: string) {
  const x = running(resId)
  release(x, now())
  save({ kind: 'resource.released' })
  return x
}

export function spending(): T.Spending {
  expire()
  const [t, o, all] = [now(), state.owner!, state.resources]
  const month = dayKey(iso(t)).slice(0, 7)
  const midnight = (day: string) => Date.parse(`${day}T00:00:00Z`)
  const start = midnight(`${month}-01`)
  const spent = (xs = all, from = start, to = t) => Math.round(sum(xs, (x) => cost(x, from, to)))
  const runs = (xs = all) => sum(xs, (x) => (x.status === 'RUNNING' ? x.monthly_cents : 0))
  const hoursLeft = (midnight(daysOf(month).at(-1)!) + DAY - t) / HOUR
  const forecast = spent() + Math.round((hoursLeft / 730) * runs())
  const left = o.credit_cents - spent()
  const out = forecast <= o.credit_cents ? 0 : left <= 0 ? t : t + (left / runs()) * 730 * HOUR
  const per_agent = state.agents.map(({ id: agent_id, name }) => {
    const mine = all.filter((x) => x.agent_id === agent_id)
    return { agent_id, name, spent_cents: spent(mine), running_monthly_cents: runs(mine) }
  })
  const days = daysOf(month)
    .filter((d) => d <= dayKey(iso(t)))
    .map((date) => ({ date, spent_cents: spent(all, midnight(date), Math.min(t, midnight(date) + DAY)) }))
  return {
    ...{ month, spent_cents: spent(), running_monthly_cents: runs(), cap_cents: o.monthly_cap_cents },
    ...{ credit_cents: o.credit_cents, month_end_forecast_cents: forecast, per_agent, days },
    credit_runs_out_on: out ? dayKey(iso(out)) : null,
  }
}

export const devices = () => state.devices
export function addDevice(name: string): T.DeviceToken {
  const device = { id: id('dev'), name, created_at: iso(now()), last_seen_at: null }
  state.devices.push(device)
  save()
  return { device, token: `dev_${crypto.randomUUID().replaceAll('-', '')}` }
}
export function removeDevice(devId: string) {
  state.devices = state.devices.filter((d) => d.id !== devId)
  save()
}
