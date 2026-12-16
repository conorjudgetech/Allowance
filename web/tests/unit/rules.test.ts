import { describe, expect, it } from 'vitest'
import { KINDS } from '../../src/lib/rules'

describe('checking an agent’s rules as the rules library does', () => {
  it('lists the kinds in the catalogue’s order', () => expect(KINDS).toEqual(['server', 'database', 'gpu']))
})
