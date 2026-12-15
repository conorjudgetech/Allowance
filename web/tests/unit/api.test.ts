import { describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { api, ApiError } from '../../src/api/client'
import { server } from '../setup'

const signUp = async () => (await api.registerOptions('Conor'), api.registerVerify({}))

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
})
