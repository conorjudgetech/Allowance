import { describe, expect, it } from 'vitest'
import { initial, stopLine, stoppedLine } from '../../src/lib/words'

describe('resources, agents and the month', () => {
  it('says what stopping does, and what it did', () => {
    expect(stopLine(0)).toBe('Nothing is running.')
    expect(stopLine(1)).toBe('1 resource will be deleted.')
    expect(stopLine(4)).toBe('4 resources will be deleted.')
    expect(stoppedLine(0, 1)).toBe('1 resource deleted')
    expect(stoppedLine(2, 2)).toBe('Deleting 2 resources')
    expect(stoppedLine(0, 0)).toBe('Nothing was running')
    expect(initial(' conor judge ')).toBe('C')
    expect(initial('')).toBe('?')
  })
})
