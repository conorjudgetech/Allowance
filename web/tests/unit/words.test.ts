import { describe, expect, it } from 'vitest'
import type { Status } from '../../src/api/types'
import {
  asks,
  initial,
  mark,
  percent,
  stopLine,
  stoppedLine,
  takesTo,
  timeLeft,
  usedLine,
} from '../../src/lib/words'
import { request } from './fixtures'

const now = Date.parse('2026-12-13T14:30:00Z')

describe('a request in the list', () => {
  it.each<[Status, string, string, boolean]>([
    ['PENDING', 'Waiting', 'waiting', false],
    ['APPROVED', 'Creating', 'quiet', false],
    ['CREATED', 'Created', 'plain', false],
    ['RELEASED', 'Deleted', 'quiet', false],
    ['DENIED', 'Refused', 'refused', true],
    ['DECLINED', 'Declined', 'quiet', true],
    ['EXPIRED', 'Not answered', 'quiet', true],
    ['CANCELLED', 'Cancelled', 'quiet', true],
    ['FAILED', 'Failed', 'refused', true],
  ])('%s reads %j (%s); amount struck through: %s', (status, word, tone, struck) =>
    expect(mark(request({ status }))).toEqual({ word, tone, struck }),
  )

  it('says what an agent asks for, and how long you have to answer', () => {
    expect(asks(request())).toBe('asks for a database')
    expect(asks(request({ kind: 'gpu' }))).toBe('asks for a GPU machine')
    expect(asks(request({ kind: 'server', status: 'CREATED' }))).toBe('asked for a server')
    expect(timeLeft('2026-12-13T14:38:00Z', now)).toBe('8 min left')
    expect(timeLeft('2026-12-13T14:30:20Z', now)).toBe('1 min left')
    expect(timeLeft('2026-12-13T14:30:00Z', now)).toBe('Time is up')
    expect(timeLeft(null, now)).toBe('')
  })

  it('says what approving would do to the agent’s limit', () => {
    expect(takesTo('Claude Code', 2539, 5000)).toBe('Takes Claude Code to €25.39 of its €50')
    expect(percent(1197, 10000)).toBe(12)
    expect(percent(2539, 5000)).toBe(51)
    expect(percent(9000, 5000)).toBe(100)
    expect(percent(5, 0)).toBe(0)
    expect(usedLine(1197, 5000)).toBe('€11.97 of €50 a month')
  })
})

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
