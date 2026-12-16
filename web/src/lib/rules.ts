import type { Kind, Rules } from '../api/types'
import { euroShort, parseEuro } from './money'

export const KINDS: Kind[] = ['server', 'database', 'gpu']

const AMOUNTS = {
  monthly_limit_cents: 'Monthly limit',
  per_resource_limit_cents: '“Refuse above”',
  ask_above_cents: '“Ask me above”',
} as const

export function problems(r: Rules): string[] {
  const out = Object.entries(AMOUNTS)
    .filter(([key]) => {
      const v = r[key as keyof typeof AMOUNTS]
      return !Number.isInteger(v) || v < 0 || v > 100_000
    })
    .map(([, name]) => `${name} must be from €0 to €1,000.`)
  if (!Number.isInteger(r.lease_days) || r.lease_days < 1 || r.lease_days > 90)
    out.push('“Deletes after” must be from 1 to 90 days.')
  if (out.length) return out
  if (r.per_resource_limit_cents > r.monthly_limit_cents)
    out.push('“Refuse above” cannot be more than the monthly limit.')
  if (r.ask_above_cents > r.per_resource_limit_cents)
    out.push('“Ask me above” cannot be more than “Refuse above”.')
  return out
}

export const loosens = (o: Rules, n: Rules) =>
  n.monthly_limit_cents > o.monthly_limit_cents ||
  n.per_resource_limit_cents > o.per_resource_limit_cents ||
  n.ask_above_cents > o.ask_above_cents ||
  n.lease_days > o.lease_days ||
  n.max_per_hour > o.max_per_hour ||
  n.kinds.some((k) => !o.kinds.includes(k))

export interface Draft {
  monthly: string
  ask: string
  per: string
  days: string
  kinds: Kind[]
}

export const draftOf = (r: Rules): Draft => ({
  monthly: euroShort(r.monthly_limit_cents),
  ask: euroShort(r.ask_above_cents),
  per: euroShort(r.per_resource_limit_cents),
  days: String(r.lease_days),
  kinds: r.kinds,
})

const TYPED = { monthly: 'the monthly limit', ask: '“Ask me above”', per: '“Refuse above”' } as const

export function read(d: Draft, base: Rules): { rules: Rules; errors: string[] } {
  const cents = { monthly: parseEuro(d.monthly), ask: parseEuro(d.ask), per: parseEuro(d.per) }
  const unread = (Object.keys(TYPED) as (keyof typeof TYPED)[])
    .filter((field) => cents[field] === null)
    .map((field) => `Enter ${TYPED[field]} as an amount, like €5 or €4.50.`)
  const rules: Rules = {
    monthly_limit_cents: cents.monthly ?? base.monthly_limit_cents,
    per_resource_limit_cents: cents.per ?? base.per_resource_limit_cents,
    ask_above_cents: cents.ask ?? base.ask_above_cents,
    kinds: KINDS.filter((k) => d.kinds.includes(k)),
    lease_days: /^\d+$/.test(d.days.trim()) ? Number(d.days) : NaN,
    max_per_hour: base.max_per_hour,
  }
  return { rules, errors: unread.length ? unread : problems(rules) }
}
