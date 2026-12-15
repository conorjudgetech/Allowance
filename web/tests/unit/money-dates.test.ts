import { describe, expect, it } from 'vitest'
import fc from 'fast-check'
import { amount, euro, euroShort, parseEuro } from '../../src/lib/money'
import {
  dayKey,
  dayLabel,
  dayLong,
  dayMonth,
  dayMonthLong,
  daysOf,
  monthName,
  soon,
  time,
  when,
} from '../../src/lib/dates'

describe('money, in whole cents', () => {
  it.each([
    [1320, '13.20', '€13.20', '€13.20'],
    [5000, '50.00', '€50.00', '€50'],
    [43, '0.43', '€0.43', '€0.43'],
    [264_000, '2,640.00', '€2,640.00', '€2,640'],
    [-1241, '-12.41', '-€12.41', '-€12.41'],
  ])('%i cents reads as %s, %s and %s', (cents, plain, price, inWords) => {
    expect(amount(cents)).toBe(plain)
    expect(euro(cents)).toBe(price)
    expect(euroShort(cents)).toBe(inWords)
  })

  it.each([
    ['50', 5000],
    ['€50', 5000],
    ['4.2', 420],
    [' €13.20 ', 1320],
    ['-5', -500],
    ['1,000', 100_000],
  ])('reads %j as %i cents', (text, cents) => expect(parseEuro(text)).toBe(cents))

  it.each(['', 'fifty', '4.205', '1.2.3', '€', '--5', '12,50'])('refuses to guess at %j', (text) =>
    expect(parseEuro(text)).toBeNull(),
  )

  it('reads back whatever it writes', () => {
    fc.assert(
      fc.property(
        fc.integer({ min: 0, max: 100_000 }),
        (c) => parseEuro(euro(c)) === c && parseEuro(euroShort(c)) === c,
      ),
    )
  })
})

describe('dates, in Dublin', () => {
  const asked = '2026-12-13T14:28:07Z'

  it('writes them the way the screens do', () => {
    expect(time(asked)).toBe('14:28')
    expect(dayLong(asked)).toBe('Sunday 13 December')
    expect(dayMonth(asked)).toBe('13 Dec')
    expect(time('2026-07-01T11:00:00Z')).toBe('12:00')
    expect(dayKey('2026-07-01T23:30:00Z')).toBe('2026-07-02')
  })

  it('reads a bare date as that day, whatever the clock', () => {
    expect(dayMonth('2026-12-20')).toBe('20 Dec')
    expect(dayKey('2026-12-20')).toBe('2026-12-20')
    expect(dayMonthLong('2026-12-28', '2026-12-13T14:30:00Z')).toBe('28 December')
    expect(dayMonthLong('2027-03-03', '2026-12-13T14:30:00Z')).toBe('3 March 2027')
    expect(monthName('2026-12')).toBe('December')
  })

  it('lists every day of a month', () => {
    expect(daysOf('2026-12')).toHaveLength(31)
    expect(daysOf('2026-12')[0]).toBe('2026-12-01')
    expect(daysOf('2026-12').at(-1)).toBe('2026-12-31')
    expect(daysOf('2027-02')).toHaveLength(28)
    expect(daysOf('2028-02')).toHaveLength(29)
  })

  it('names days as the list on Home does', () => {
    const now = new Date('2026-12-13T14:30:00Z')
    expect(dayLabel('2026-12-13T09:02:00Z', now)).toBe('Today')
    expect(dayLabel('2026-12-12T23:59:00Z', now)).toBe('Yesterday')
    expect(dayLabel('2026-12-11T17:15:00Z', now)).toBe('Friday')
    expect(dayLabel('2026-12-02T10:30:00Z', now)).toBe('Wednesday 2 December')
    expect(dayLabel('2026-12-14T10:30:00Z', now)).toBe('Tomorrow')
    expect(dayLabel('2026-12-15T10:30:00Z', now)).toBe('Tuesday 15 December')
  })

  it('says when, near today in words and otherwise as a date', () => {
    const now = new Date('2026-12-13T14:30:00Z')
    expect(when('2026-12-13T16:20:00Z', now)).toBe('Today, 16:20')
    expect(when('2026-12-14T16:20:00Z', now)).toBe('Tomorrow, 16:20')
    expect(when('2026-12-12T18:58:00Z', now)).toBe('Yesterday, 18:58')
    expect(when('2026-12-20T12:31:00Z', now)).toBe('20 Dec, 12:31')
    expect(soon('2026-12-13T16:20:00Z', now)).toBe('today')
    expect(soon('2026-12-14T16:20:00Z', now)).toBe('tomorrow')
    expect(soon('2026-12-20T12:31:00Z', now)).toBe('20 Dec')
    expect(soon('2026-12-12T12:31:00Z', now)).toBe('12 Dec')
  })
})
