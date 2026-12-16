import { http, HttpResponse, sse } from 'msw'
import type { Rules } from '../api/types'
import * as db from './db'

type Body = Rules & {
  name: string
  display_name: string
  frozen: boolean
  monthly_cap_cents: number
  assertion?: object
  size?: string
}
type Args = { id: string; body: Body & { rules: Rules } }

function route(
  method: 'get' | 'post' | 'put' | 'patch' | 'delete',
  path: string,
  fn: (a: Args) => unknown,
  open = false,
) {
  return http[method](`*${path}`, async ({ request, params }) => {
    const json = (status: number, code: string, message: string) =>
      HttpResponse.json({ code, message, errors: [] }, { status })
    if (!open && !db.signedIn()) return json(401, 'NOT_SIGNED_IN', 'Sign in first.')
    try {
      const body = (method === 'get' ? {} : await request.json().catch(() => ({}))) as Args['body']
      const out = fn({ id: String(params.id), body })
      return out === undefined ? new HttpResponse(null, { status: 204 }) : HttpResponse.json(out)
    } catch (e) {
      const no = e as { status?: number; code?: string; message: string }
      if (!no.status || !no.code) throw e
      return json(no.status, no.code, no.message)
    }
  })
}

const hex = () => crypto.randomUUID().replaceAll('-', '')
const options = (more = {}) => ({
  public_key: { challenge: hex(), rpId: location.hostname, userVerification: 'required', ...more },
})
let name = 'You'
const register = ({ body }: Args) => {
  name = body.display_name
  const algs = [-7, -257].map((alg) => ({ type: 'public-key', alg }))
  const user = { id: hex().slice(0, 16), name, displayName: name }
  const authenticatorSelection = { residentKey: 'required', userVerification: 'required' }
  const rp = { name: 'Allowance', id: location.hostname }
  return options({ rp, user, pubKeyCredParams: algs, authenticatorSelection })
}

export const handlers = [
  route('post', '/v1/auth/register/options', register, true),
  route('post', '/v1/auth/register/verify', () => db.signUp(name), true),
  route('post', '/v1/auth/login/options', () => options(), true),
  route('post', '/v1/auth/login/verify', db.signInAgain, true),
  route('post', '/v1/auth/step-up/options', () => options()),
  route('post', '/v1/auth/logout', () => void db.signOut()),
  route('get', '/v1/me', db.me),
  route('get', '/v1/owner', db.owner),
  route('patch', '/v1/owner', ({ body }) => db.setCap(body)),
  route('put', '/v1/owner/freeze', ({ body }) => db.stop(body.frozen === true, body.assertion)),
  route('get', '/v1/agents', db.agents),
  route('post', '/v1/agents', ({ body }) => db.addAgent(body.name, body.rules)),
  route('delete', '/v1/agents/:id', ({ id }) => db.removeAgent(id)),
  route('post', '/v1/agents/:id/token', ({ id }) => db.newKey(id)),
  route('put', '/v1/agents/:id/rules', ({ id, body }) => db.putRules(id, body)),
  route('post', '/v1/agents/:id/resume', ({ id, body }) => db.resume(id, body.assertion)),
  route('get', '/v1/requests', db.requests),
  route('get', '/v1/requests/:id', ({ id }) => db.request(id)),
  route('get', '/v1/requests/:id/context', ({ id }) => db.context(id)),
  route('post', '/v1/requests/:id/approval/options', () => options()),
  route('post', '/v1/requests/:id/approval', ({ id, body }) => db.approve(id, body)),
  route('post', '/v1/requests/:id/decline', ({ id }) => db.decline(id)),
  route('get', '/v1/resources', db.resources),
  route('post', '/v1/resources/:id/keep', ({ id }) => db.keep(id)),
  route('post', '/v1/resources/:id/release', ({ id }) => db.letGo(id)),
  route('get', '/v1/spending', db.spending),
  route('get', '/v1/catalogue', db.catalogue, true),
  route('get', '/v1/devices', db.devices),
  route('post', '/v1/devices', ({ body }) => db.addDevice(body.name)),
  route('delete', '/v1/devices/:id', ({ id }) => db.removeDevice(id)),
  route('get', '/v1/push/vapid-public-key', () => ({ key: null })),
]

export const liveHandler = () =>
  sse('*/v1/events', ({ client, request }) => {
    const off = db.subscribe((e) => client.send({ data: JSON.stringify(e) }))
    request.signal.addEventListener('abort', off)
  })
