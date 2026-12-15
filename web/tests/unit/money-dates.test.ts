import { describe, expect, it } from 'vitest'
import fc from 'fast-check'
import { amount, euro, euroShort, parseEuro } from '../../src/lib/money'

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
