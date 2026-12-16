import { describe, expect, it } from 'vitest'
import type { Status } from '../../src/api/types'
import {
  asks,
  cancelledByStop,
  creditLine,
  forecastLine,
  happened,
  hidden,
  initial,
  keepLabel,
  kindsLine,
  mark,
  mcpCommand,
  pausedWhy,
  percent,
  resourceNote,
  stopLine,
  stoppedLine,
  takesTo,
  timeLeft,
  usedLine,
} from '../../src/lib/words'
import { agent, request, resource, spending } from './fixtures'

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

describe('what happened after the rules answered', () => {
  const decided_at = '2026-12-13T14:29:00Z'

  it.each<[Status, 'ALLOW' | 'ASK', string]>([
    ['PENDING', 'ASK', ''],
    ['DENIED', 'ASK', ''],
    ['CREATED', 'ALLOW', ''],
    ['CREATED', 'ASK', 'You approved it at 14:29.'],
    ['APPROVED', 'ASK', 'You approved it at 14:29. Being created.'],
    ['APPROVED', 'ALLOW', 'Being created.'],
    ['FAILED', 'ASK', 'You approved it at 14:29. Azure could not create it.'],
    ['DECLINED', 'ASK', 'You declined it at 14:29.'],
    ['EXPIRED', 'ASK', 'Not answered by 14:38. Nothing was created.'],
    ['CANCELLED', 'ASK', 'Cancelled.'],
  ])('%s after %s: %j', (status, outcome, words) =>
    expect(happened(request({ status, outcome, decided_at }))).toBe(words),
  )

  it('says when what it created was deleted', () => {
    const gone = resource({ status: 'RELEASED', released_at: '2026-12-14T09:00:00Z' })
    expect(happened(request({ status: 'RELEASED', decided_at }), gone)).toBe(
      'You approved it at 14:29. Deleted on 14 Dec.',
    )
    expect(happened(request({ status: 'RELEASED', outcome: 'ALLOW' }))).toBe('Deleted.')
  })

  it('knows a request cancelled by the stop, from the API’s reason or the time of the stop', () => {
    const cancelled = request({ status: 'CANCELLED', decided_at: '2026-12-13T14:30:01Z' })
    expect(cancelledByStop(cancelled)).toBe(false)
    expect(cancelledByStop(cancelled, '2026-12-13T14:30:00Z')).toBe(true)
    expect(cancelledByStop(cancelled, '2026-12-13T14:20:00Z')).toBe(false)
    expect(happened(cancelled, undefined, '2026-12-13T14:30:00Z')).toBe(
      'Cancelled when all agents were stopped.',
    )
    const said = request({ status: 'CANCELLED', reasons: [{ code: 'FROZEN', message: 'Stopped.' }] })
    expect(cancelledByStop(said)).toBe(true)
    expect(cancelledByStop(request({ reasons: said.reasons }))).toBe(false)
  })
})

describe('resources, agents and the month', () => {
  it('says when a resource is deleted, or what became of it', () => {
    expect(resourceNote(resource(), now)).toBe('Deletes 20 Dec')
    expect(resourceNote(resource({ lease_until: '2026-12-14T12:31:00Z' }), now)).toBe('Deletes tomorrow')
    expect(resourceNote(resource({ lease_until: '2026-12-13T18:00:00Z' }), now)).toBe('Deletes today')
    expect(resourceNote(resource({ status: 'CREATING' }), now)).toBe('Being created')
    expect(resourceNote(resource({ status: 'FAILED' }), now)).toBe('Could not be created')
    const gone = resource({ status: 'RELEASED', released_at: '2026-12-09T10:30:00Z' })
    expect(resourceNote(gone, now)).toBe('Deleted 9 Dec')
    expect(resourceNote({ ...gone, released_at: null }, now)).toBe('Deleted')
    expect(keepLabel(7, now)).toBe('Keep until 20 Dec')
    expect(keepLabel(1, now)).toBe('Keep until 14 Dec')
  })

  it('lists what an agent can create, in the catalogue’s order', () => {
    expect(kindsLine(['database', 'server'])).toBe('Servers, databases')
    expect(kindsLine(['gpu', 'server', 'database'])).toBe('Servers, databases, GPU machines')
    expect(kindsLine(['gpu'])).toBe('GPU machines')
    expect(kindsLine([])).toBe('Nothing')
  })

  it('says why an agent is paused, whether the API sends a sentence or a code', () => {
    const paused = (paused_reason: string | null) => agent({ paused: true, paused_reason })
    expect(pausedWhy(paused('Paused: it kept asking for the same thing.'))).toBe(
      'It kept asking for the same thing.',
    )
    expect(pausedWhy(paused('Claude Code asked too often. Paused.'))).toBe('Asked too often.')
    expect(pausedWhy(paused('It asked too often.'))).toBe('It asked too often.')
    expect(pausedWhy(paused('LOOP'))).toBe('It kept asking for the same thing.')
    expect(pausedWhy(paused('RATE_LIMIT'))).toBe('')
    expect(pausedWhy(paused(null))).toBe('')
  })

  it('writes the command that connects Claude Code, and hides the key in it on screen', () => {
    const command = mcpCommand('alw_0123456789abcdef', 'https://api.allowance.pro')
    expect(command).toBe(
      'claude mcp add --transport http allowance https://api.allowance.pro/mcp --header "Authorization: Bearer alw_0123456789abcdef"',
    )
    expect(hidden(command, 'alw_0123456789abcdef')).toBe(
      'claude mcp add --transport http allowance https://api.allowance.pro/mcp --header "Authorization: Bearer alw_••••••••••••"',
    )
    expect(hidden('dev_abcdef', 'dev_abcdef')).toBe('dev_••••••••••••')
  })

  it('writes the month’s forecast and how long the credit lasts', () => {
    expect(forecastLine(spending())).toBe('About €8.30 by 31 Dec')
    expect(creditLine(spending(), now)).toBe('€130 a month')
    expect(creditLine(spending({ credit_runs_out_on: '2026-12-28' }), now)).toBe(
      '€130 a month, runs out 28 December',
    )
    expect(creditLine(spending({ credit_runs_out_on: '2027-03-03' }), now)).toBe(
      '€130 a month, runs out 3 March 2027',
    )
  })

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
