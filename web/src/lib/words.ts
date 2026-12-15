const count = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`

export const stopLine = (running: number) =>
  running === 0 ? 'Nothing is running.' : `${count(running, 'resource')} will be deleted.`

export const stoppedLine = (deleting: number, deleted: number) =>
  deleting
    ? `Deleting ${count(deleting, 'resource')}`
    : deleted
      ? `${count(deleted, 'resource')} deleted`
      : 'Nothing was running'

export const initial = (name: string) => name.trim().charAt(0).toUpperCase() || '?'
