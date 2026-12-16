import { describe, expect, it } from 'vitest'
import { draftOf, KINDS, loosens, problems, read } from '../../src/lib/rules'
import { notificationFor } from '../../src/lib/notify'
import { rules } from './fixtures'

describe('checking an agent’s rules as the rules library does', () => {
  it('accepts Claude Code’s rules', () => expect(problems(rules)).toEqual([]))

  it.each([
    [{ monthly_limit_cents: -500 }, 'Monthly limit must be from €0 to €1,000.'],
    [{ monthly_limit_cents: 100_001 }, 'Monthly limit must be from €0 to €1,000.'],
    [{ per_resource_limit_cents: 12.5 }, '“Refuse above” must be from €0 to €1,000.'],
    [{ ask_above_cents: -1 }, '“Ask me above” must be from €0 to €1,000.'],
    [{ per_resource_limit_cents: 6000 }, '“Refuse above” cannot be more than the monthly limit.'],
    [{ ask_above_cents: 2500 }, '“Ask me above” cannot be more than “Refuse above”.'],
    [{ lease_days: 0 }, '“Deletes after” must be from 1 to 90 days.'],
    [{ lease_days: 91 }, '“Deletes after” must be from 1 to 90 days.'],
    [{ lease_days: 2.5 }, '“Deletes after” must be from 1 to 90 days.'],
  ])('refuses %j in words', (change, words) => expect(problems({ ...rules, ...change })).toEqual([words]))

  it('lets every limit be the same, from nothing to €1,000', () => {
    expect(
      problems({ ...rules, monthly_limit_cents: 0, per_resource_limit_cents: 0, ask_above_cents: 0 }),
    ).toEqual([])
    const most = { monthly_limit_cents: 100_000, per_resource_limit_cents: 100_000, ask_above_cents: 100_000 }
    expect(problems({ ...rules, ...most })).toEqual([])
  })

  it('knows when a change loosens the rules, so the passkey is needed', () => {
    expect(loosens(rules, { ...rules, monthly_limit_cents: 8000 })).toBe(true)
    expect(loosens(rules, { ...rules, per_resource_limit_cents: 2500 })).toBe(true)
    expect(loosens(rules, { ...rules, ask_above_cents: 1500 })).toBe(true)
    expect(loosens(rules, { ...rules, kinds: ['server', 'database', 'gpu'] })).toBe(true)
    expect(loosens(rules, { ...rules, lease_days: 14 })).toBe(true)
    expect(loosens(rules, { ...rules, max_per_hour: 20 })).toBe(true)
    expect(loosens(rules, { ...rules, ask_above_cents: 500, lease_days: 3 })).toBe(false)
    expect(loosens(rules, { ...rules, monthly_limit_cents: 3000, kinds: ['server'] })).toBe(false)
    expect(loosens(rules, rules)).toBe(false)
  })

  it('lists the kinds in the catalogue’s order', () => expect(KINDS).toEqual(['server', 'database', 'gpu']))
})

describe('an agent’s rules as rows you type in', () => {
  it('shows the saved rules as text, and reads them back unchanged', () => {
    const draft = draftOf(rules)
    expect(draft).toEqual({
      monthly: '€50',
      ask: '€10',
      per: '€20',
      days: '7',
      kinds: ['server', 'database'],
    })
    expect(read(draft, rules)).toEqual({ rules, errors: [] })
  })

  it('reads what was typed, with or without the € sign, and keeps the kinds in the catalogue’s order', () => {
    const typed = { monthly: '80', ask: ' €4.50 ', per: '€25', days: '14', kinds: ['gpu', 'server'] as const }
    expect(read({ ...typed, kinds: [...typed.kinds] }, rules).rules).toEqual({
      ...rules,
      monthly_limit_cents: 8000,
      ask_above_cents: 450,
      per_resource_limit_cents: 2500,
      lease_days: 14,
      kinds: ['server', 'gpu'],
    })
  })

  it('says what it cannot read, before checking anything else', () => {
    const draft = draftOf(rules)
    expect(read({ ...draft, per: 'twenty' }, rules).errors).toEqual([
      'Enter “Refuse above” as an amount, like €5 or €4.50.',
    ])
    expect(read({ ...draft, monthly: '', ask: '1,5' }, rules).errors).toEqual([
      'Enter the monthly limit as an amount, like €5 or €4.50.',
      'Enter “Ask me above” as an amount, like €5 or €4.50.',
    ])
    expect(read({ ...draft, days: 'a week' }, rules).errors).toEqual([
      '“Deletes after” must be from 1 to 90 days.',
    ])
    expect(read({ ...draft, per: '€60' }, rules).errors).toEqual([
      '“Refuse above” cannot be more than the monthly limit.',
    ])
  })
})

describe('a web push on the phone', () => {
  it('shows the API’s words and opens the request it is about', () => {
    expect(
      notificationFor({ title: 'Claude Code wants a database', body: '€13 a month', request_id: 'r1' }),
    ).toEqual({
      title: 'Claude Code wants a database',
      body: '€13 a month',
      tag: 'r1',
      url: '/requests/r1',
    })
    expect(notificationFor({})).toEqual({ title: 'Allowance', body: '', tag: 'allowance', url: '/' })
    expect(notificationFor({ url: '/agents' }).url).toBe('/agents')
  })
})
