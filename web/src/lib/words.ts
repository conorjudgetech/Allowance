import type { Agent, Kind, Request, Resource, Spending, Status } from '../api/types'
import { dayMonth, dayMonthLong, daysOf, soon, time } from './dates'
import { euro, euroShort } from './money'
import { KINDS } from './rules'

const ONE: Record<Kind, string> = { server: 'a server', database: 'a database', gpu: 'a GPU machine' }
export const KIND_MANY: Record<Kind, string> = {
  server: 'Servers',
  database: 'Databases',
  gpu: 'GPU machines',
}
const count = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`

export type Tone = 'plain' | 'quiet' | 'waiting' | 'refused'
export interface Mark {
  word: string
  tone: Tone
  struck: boolean
}
const MARKS: Record<Status, Mark> = {
  PENDING: { word: 'Waiting', tone: 'waiting', struck: false },
  APPROVED: { word: 'Creating', tone: 'quiet', struck: false },
  CREATED: { word: 'Created', tone: 'plain', struck: false },
  RELEASED: { word: 'Deleted', tone: 'quiet', struck: false },
  DENIED: { word: 'Refused', tone: 'refused', struck: true },
  DECLINED: { word: 'Declined', tone: 'quiet', struck: true },
  EXPIRED: { word: 'Not answered', tone: 'quiet', struck: true },
  CANCELLED: { word: 'Cancelled', tone: 'quiet', struck: true },
  FAILED: { word: 'Failed', tone: 'refused', struck: true },
}
export const mark = (r: Request): Mark => MARKS[r.status]

export const asks = (r: Request) => `${r.status === 'PENDING' ? 'asks' : 'asked'} for ${ONE[r.kind]}`

export function timeLeft(until: string | null, now: number): string {
  if (!until) return ''
  const minutes = Math.ceil((Date.parse(until) - now) / 60_000)
  return minutes > 0 ? `${minutes} min left` : 'Time is up'
}

export const takesTo = (name: string, after: number, limit: number) =>
  `Takes ${name} to ${euro(after)} of its ${euroShort(limit)}`

export const percent = (part: number, whole: number) =>
  whole > 0 ? Math.min(100, Math.max(0, Math.round((part / whole) * 100))) : 0

export const usedLine = (running: number, limit: number) => `${euro(running)} of ${euroShort(limit)} a month`

export const cancelledByStop = (r: Request, stoppedAt?: string | null) =>
  r.status === 'CANCELLED' &&
  (r.reasons.some((x) => x.code === 'FROZEN') ||
    (!!stoppedAt && !!r.decided_at && Math.abs(Date.parse(r.decided_at) - Date.parse(stoppedAt)) < 5000))

export function happened(r: Request, made?: Resource, stoppedAt?: string | null): string {
  const you = r.outcome === 'ASK' && r.decided_at ? `You approved it at ${time(r.decided_at)}.` : ''
  const then = (words: string) => (you ? `${you} ${words}` : words)
  switch (r.status) {
    case 'CREATED':
      return you
    case 'APPROVED':
      return then('Being created.')
    case 'FAILED':
      return then('Azure could not create it.')
    case 'RELEASED':
      return then(made?.released_at ? `Deleted on ${dayMonth(made.released_at)}.` : 'Deleted.')
    case 'DECLINED':
      return r.decided_at ? `You declined it at ${time(r.decided_at)}.` : 'You declined it.'
    case 'EXPIRED':
      return `Not answered ${r.expires_at ? `by ${time(r.expires_at)}` : 'in time'}. Nothing was created.`
    case 'CANCELLED':
      return cancelledByStop(r, stoppedAt) ? 'Cancelled when all agents were stopped.' : 'Cancelled.'
    default:
      return ''
  }
}

export function resourceNote(x: Resource, now: number): string {
  if (x.status === 'CREATING') return 'Being created'
  if (x.status === 'FAILED') return 'Could not be created'
  if (x.status === 'RUNNING') return `Deletes ${soon(x.lease_until, new Date(now))}`
  return x.released_at ? `Deleted ${dayMonth(x.released_at)}` : 'Deleted'
}

export const keepLabel = (days: number, now: number) =>
  `Keep until ${dayMonth(new Date(now + days * 86_400_000).toISOString())}`

export function kindsLine(kinds: Kind[]): string {
  const words = KINDS.filter((k) => kinds.includes(k)).map((k, i) =>
    i === 0 || k === 'gpu' ? KIND_MANY[k] : KIND_MANY[k].toLowerCase(),
  )
  return words.join(', ') || 'Nothing'
}

export function pausedWhy(a: Agent): string {
  const why = a.paused_reason?.trim() ?? ''
  if (/^[A-Z_]*$/.test(why)) return why === 'LOOP' ? 'It kept asking for the same thing.' : ''
  const first = (why.match(/^.*?[.!?](?=\s|$)/)?.[0] ?? why)
    .replace(`${a.name} `, '')
    .replace(/^Paused:\s*/, '')
  return first.charAt(0).toUpperCase() + first.slice(1)
}

export const mcpCommand = (token: string, apiUrl: string) =>
  `claude mcp add --transport http allowance ${apiUrl}/mcp --header "Authorization: Bearer ${token}"`

export const hidden = (text: string, secret: string) =>
  text.replace(secret, `${secret.slice(0, 4)}${'•'.repeat(12)}`)

export const forecastLine = (s: Spending) =>
  `About ${euro(s.month_end_forecast_cents)} by ${dayMonth(daysOf(s.month).at(-1)!)}`

export const creditLine = (s: Spending, now: number) =>
  `${euroShort(s.credit_cents)} a month${
    s.credit_runs_out_on ? `, runs out ${dayMonthLong(s.credit_runs_out_on, new Date(now))}` : ''
  }`

export const stopLine = (running: number) =>
  running === 0 ? 'Nothing is running.' : `${count(running, 'resource')} will be deleted.`

export const stoppedLine = (deleting: number, deleted: number) =>
  deleting
    ? `Deleting ${count(deleting, 'resource')}`
    : deleted
      ? `${count(deleted, 'resource')} deleted`
      : 'Nothing was running'

export const initial = (name: string) => name.trim().charAt(0).toUpperCase() || '?'
