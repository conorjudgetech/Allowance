import { describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { api, API_URL, ApiError, rulesOf } from '../../src/api/client'
import { server } from '../setup'
import { rules } from './fixtures'

const signUp = async () => (await api.registerOptions('Conor'), api.registerVerify({}))
const yes = { id: 'passkey', response: {} }
const waiting = async () => (await api.requests()).find((r) => r.status === 'PENDING')!

describe('the API client, against the mock', () => {
  it('needs a passkey before anything else', async () => {
    await expect(api.owner()).rejects.toMatchObject({ status: 401, problem: { code: 'NOT_SIGNED_IN' } })
    expect(await signUp()).toMatchObject({ display_name: 'Conor' })
    expect(await api.me()).toMatchObject({ display_name: 'Conor' })
    expect(await api.owner()).toMatchObject({
      frozen: false,
      monthly_cap_cents: 10_000,
      credit_cents: 13_000,
    })
    expect((await api.loginOptions()).public_key.challenge).toMatch(/^[\w-]{16,}$/)
    expect(await api.loginVerify({})).toMatchObject({ display_name: 'Conor' })
  })

  it('reads the seeded month: five requests, newest first, each with the rules library’s reasons', async () => {
    await signUp()
    const requests = await api.requests()
    expect(requests.map((r) => `${r.size_label} ${r.outcome} ${r.status}`)).toEqual([
      'Database ASK PENDING',
      'Large GPU machine DENY DENIED',
      'Small server ASK CREATED',
      'Medium server DENY DENIED',
      'Small database ALLOW RELEASED',
    ])
    expect(requests[0]!.reasons.map((x) => x.message)).toEqual([
      'Requests over €10 a month need your approval.',
    ])
    expect(requests[1]!.reasons.map((x) => x.message)).toEqual([
      'GPU machines are not allowed for Claude Code.',
      '€3,177.40 a month is over the €20 limit per resource.',
      "Over Claude Code's monthly limit: €38.03 of €50 left.",
    ])
    expect(requests[3]!.reasons[0]!.message).toBe('€23.94 a month is over the €20 limit per resource.')
    expect(requests[4]!.reasons[0]!.message).toBe('€4.47 a month is within the limits.')
  })

  it('reads what a waiting request would cost, and the smaller size that could be approved instead', async () => {
    await signUp()
    const db = await waiting()
    expect(await api.request(db.id)).toEqual(db)
    expect(await api.context(db.id)).toMatchObject({
      per_day_cents: 44,
      cheaper: { size: 'Basic', size_label: 'Small database', monthly_cents: 447, per_day_cents: 15 },
      room_left_cents: 3803,
      share_of_room_pct: 35,
      lease_days: 7,
      expires_on: '2026-12-20',
    })
    await expect(api.request('nope')).rejects.toMatchObject({ status: 404 })
  })

  it('reads the catalogue without signing in: every size, with what it is', async () => {
    const sizes = await api.catalogue()
    expect(sizes).toHaveLength(8)
    expect(sizes.find((x) => x.size === 'S0')).toMatchObject({
      kind: 'database',
      label: 'Database',
      specs: '10 DTUs, 250 GB',
      monthly_cents: 1342,
    })
  })

  it('approves with the passkey: the assertion, and a smaller size when asked for one', async () => {
    await signUp()
    const db = await waiting()
    const sent = vi.spyOn(globalThis, 'fetch')
    const { public_key } = await api.approvalOptions(db.id)
    expect(public_key.userVerification).toBe('required')
    const approved = await api.approve(db.id, yes, 'Basic')
    expect(approved).toMatchObject({ status: 'CREATED', size: 'S0' })
    expect(approved.reasons.at(-1)).toEqual({
      code: 'APPROVED_SMALLER',
      message: 'Approved as Small database (Basic) at €4.47 a month instead of S0.',
    })
    const [url, init] = sent.mock.calls.at(-1)!
    expect(url).toBe(`${API_URL}/v1/requests/${db.id}/approval`)
    expect(JSON.parse(String(init!.body))).toEqual({ assertion: yes, size: 'Basic' })
    const made = (await api.resources()).find((x) => x.request_id === db.id)
    expect(made).toMatchObject({
      size: 'Basic',
      size_label: 'Small database',
      monthly_cents: 447,
      status: 'RUNNING',
    })
    await expect(api.decline(db.id)).rejects.toMatchObject({ status: 409, problem: { code: 'NOT_WAITING' } })
  })

  it('sends no size when approving exactly what was asked, and refuses a bigger one', async () => {
    await signUp()
    const db = await waiting()
    await expect(api.approve(db.id, yes, 'S2')).rejects.toMatchObject({ status: 422 })
    const sent = vi.spyOn(globalThis, 'fetch')
    await api.approve(db.id, yes)
    expect(JSON.parse(String(sent.mock.calls.at(-1)![1]!.body))).toEqual({ assertion: yes })
  })

  it('declines', async () => {
    await signUp()
    expect(await api.decline((await waiting()).id)).toMatchObject({ status: 'DECLINED' })
  })

  it('keeps a resource another period, and lets it go', async () => {
    await signUp()
    const [server_] = (await api.resources()).filter((x) => x.status === 'RUNNING')
    expect(server_).toMatchObject({ size_label: 'Small server', cost_so_far_cents: 3 })
    expect((await api.keep(server_!.id)).lease_until).toBe('2026-12-20T14:30:00.000Z')
    expect(await api.letGo(server_!.id)).toMatchObject({ status: 'RELEASED' })
    await expect(api.keep(server_!.id)).rejects.toMatchObject({
      status: 409,
      problem: { code: 'NOT_RUNNING' },
    })
  })

  it('needs the passkey to loosen the rules, not to tighten them, and refuses rules that cannot hold', async () => {
    await signUp()
    const [claude] = await api.agents()
    expect(await api.putRules(claude!.id, { ...rules, ask_above_cents: 500 })).toMatchObject({
      ask_above_cents: 500,
    })
    const gpu = { ...rules, kinds: [...rules.kinds, 'gpu' as const] }
    await expect(api.putRules(claude!.id, gpu)).rejects.toMatchObject({
      status: 403,
      problem: { code: 'STEP_UP_REQUIRED' },
    })
    expect(await api.putRules(claude!.id, gpu, yes)).toMatchObject({ kinds: ['server', 'database', 'gpu'] })
    await expect(
      api.putRules(claude!.id, { ...rules, per_resource_limit_cents: 9000 }),
    ).rejects.toMatchObject({
      status: 422,
      message: '“Refuse above” cannot be more than the monthly limit.',
    })
  })

  it('sends only the fields of Rules', () => {
    expect(rulesOf({ ...rules, sentence: 'extra' } as typeof rules)).toEqual(rules)
  })

  it('stops every agent at once, and restarts them only with the passkey', async () => {
    await signUp()
    expect(await api.stop(true)).toMatchObject({ frozen: true, frozen_at: '2026-12-13T14:30:00.000Z' })
    expect((await api.resources()).every((x) => x.status === 'RELEASED')).toBe(true)
    expect((await api.requests())[0]).toMatchObject({ status: 'CANCELLED' })
    await expect(api.stop(false)).rejects.toMatchObject({ status: 403 })
    expect(await api.stop(false, yes)).toMatchObject({ frozen: false })
  })

  it('adds an agent and makes it a key, shown with the command that connects it', async () => {
    await signUp()
    const codex = await api.addAgent('Codex', rules)
    expect(codex).toMatchObject({ name: 'Codex', paused: false, rules })
    const { token, command } = await api.newKey(codex.id)
    expect(command).toBe(
      `claude mcp add --transport http allowance https://api.allowance.pro/mcp --header "Authorization: Bearer ${token}"`,
    )
    expect(JSON.stringify(await api.agents())).not.toContain(token)
    await expect(api.resume(codex.id, undefined as never)).rejects.toMatchObject({ status: 403 })
    expect(await api.resume(codex.id, yes)).toMatchObject({ paused: false })
  })

  it('removes an agent: what it asked for is cancelled, and what it created keeps running', async () => {
    await signUp()
    const [claude] = await api.agents()
    expect(await api.removeAgent(claude!.id)).toBeUndefined()
    expect(await api.agents()).toEqual([])
    expect((await api.requests())[0]).toMatchObject({ size_label: 'Database', status: 'CANCELLED' })
    expect((await api.resources())[0]).toMatchObject({ name: 'staging-web', status: 'RUNNING' })
    await expect(api.removeAgent(claude!.id)).rejects.toMatchObject({ status: 404 })
  })

  it('lowers the limit for all agents at once, and raises it only with the passkey', async () => {
    await signUp()
    expect(await api.setCap(7000)).toMatchObject({ monthly_cap_cents: 7000 })
    await expect(api.setCap(9000)).rejects.toMatchObject({
      status: 403,
      problem: { code: 'STEP_UP_REQUIRED' },
    })
    const sent = vi.spyOn(globalThis, 'fetch')
    expect(await api.setCap(9000, yes)).toMatchObject({ monthly_cap_cents: 9000 })
    const [url, init] = sent.mock.calls.at(-1)!
    expect([url, init!.method]).toEqual([`${API_URL}/v1/owner`, 'PATCH'])
    expect(JSON.parse(String(init!.body))).toEqual({ monthly_cap_cents: 9000, assertion: yes })
    await expect(api.setCap(100_001, yes)).rejects.toMatchObject({ status: 422 })
  })

  it('signs out, and then needs the passkey again', async () => {
    await signUp()
    expect(await api.signOut()).toBeUndefined()
    await expect(api.me()).rejects.toMatchObject({ status: 401 })
    expect(await api.loginVerify({})).toMatchObject({ display_name: 'Conor' })
  })

  it('takes an agent whether the API answers with it alone or with a key', async () => {
    await signUp()
    const agent = { id: 'a1', name: 'Codex', paused: false, paused_reason: null, rules, created_at: '' }
    server.use(http.post('*/v1/agents', () => HttpResponse.json({ agent, token: 'alw_x' })))
    expect(await api.addAgent('Codex', rules)).toEqual(agent)
  })

  it('reads a list whether the API sends it bare or as a page', async () => {
    await signUp()
    const bare = await api.agents()
    server.use(
      http.get('*/v1/agents', () => HttpResponse.json({ items: bare, page: 1, page_size: 50, total: 1 })),
    )
    expect(await api.agents()).toEqual(bare)
  })

  it('reads the month: what was spent, what runs, each agent, and the forecast', async () => {
    await signUp()
    expect(await api.spending()).toMatchObject({
      month: '2026-12',
      spent_cents: 106,
      running_monthly_cents: 1197,
      cap_cents: 10_000,
      month_end_forecast_cents: 830,
      credit_runs_out_on: null,
      per_agent: [{ name: 'Claude Code', spent_cents: 106, running_monthly_cents: 1197 }],
    })
  })

  it('adds and removes a stop button, whose key is shown once', async () => {
    await signUp()
    const { device, token } = await api.addDevice('Pi stop button')
    expect(token).toMatch(/^dev_/)
    expect(await api.devices()).toEqual([device])
    expect(await api.removeDevice(device.id)).toBeUndefined()
    expect(await api.devices()).toEqual([])
  })

  it('says what went wrong in a sentence, even offline or without one from the API', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValueOnce(new TypeError('Failed to fetch'))
    const offline = await api.me().catch((e: unknown) => e)
    expect(offline).toBeInstanceOf(ApiError)
    expect(offline).toMatchObject({
      status: 0,
      message: 'Allowance cannot be reached. Check the connection.',
    })
    server.use(http.get('*/v1/me', () => new HttpResponse('<html>', { status: 502 })))
    await expect(api.me()).rejects.toMatchObject({ status: 502, problem: { code: 'HTTP_502' } })
  })

  it('asks for push only through the API’s key', async () => {
    await signUp()
    expect(await api.vapidKey()).toEqual({ key: null })
    server.use(http.post('*/v1/push-subscriptions', () => new HttpResponse(null, { status: 201 })))
    const sent = vi.spyOn(globalThis, 'fetch')
    await api
      .subscribePush({ endpoint: 'https://push.example/1', keys: { p256dh: 'k', auth: 'a' } })
      .catch(() => {})
    expect(JSON.parse(String(sent.mock.calls.at(-1)![1]!.body))).toEqual({
      endpoint: 'https://push.example/1',
      keys: { p256dh: 'k', auth: 'a' },
    })
  })
})

describe('live events', () => {
  it('keep the event’s own kind, not the resource kind in its payload', async () => {
    const { fromServer } = await import('../../src/api/live')
    const heard = fromServer({
      id: 7,
      kind: 'request.created',
      request_id: 'r1',
      payload: { status: 'PENDING', outcome: 'ASK', kind: 'database', size: 'S0' },
    })
    expect(heard).toMatchObject({
      kind: 'request.created',
      request_id: 'r1',
      status: 'PENDING',
      outcome: 'ASK',
    })
  })
})
