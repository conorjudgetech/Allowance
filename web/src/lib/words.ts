import { euro, euroShort } from './money'
const count = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`

export const takesTo = (name: string, after: number, limit: number) =>
  `Takes ${name} to ${euro(after)} of its ${euroShort(limit)}`

export const percent = (part: number, whole: number) =>
  whole > 0 ? Math.min(100, Math.max(0, Math.round((part / whole) * 100))) : 0

export const usedLine = (running: number, limit: number) => `${euro(running)} of ${euroShort(limit)} a month`

export const stopLine = (running: number) =>
  running === 0 ? 'Nothing is running.' : `${count(running, 'resource')} will be deleted.`

export const stoppedLine = (deleting: number, deleted: number) =>
  deleting
    ? `Deleting ${count(deleting, 'resource')}`
    : deleted
      ? `${count(deleted, 'resource')} deleted`
      : 'Nothing was running'

export const initial = (name: string) => name.trim().charAt(0).toUpperCase() || '?'
