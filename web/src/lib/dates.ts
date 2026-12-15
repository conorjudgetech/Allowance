const DUBLIN = 'Europe/Dublin'
const DAY = 86_400_000

type Parts = Record<'weekday' | 'day' | 'month' | 'year' | 'hour' | 'minute', string>
let format: Intl.DateTimeFormat | undefined

const instant = (when: string | Date) =>
  typeof when === 'string' && when.length === 10 ? new Date(`${when}T12:00:00Z`) : new Date(when)

function parts(when: string | Date): Parts {
  format ??= new Intl.DateTimeFormat('en-GB', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
    timeZone: DUBLIN,
  })
  return Object.fromEntries(format.formatToParts(instant(when)).map((p) => [p.type, p.value])) as Parts
}

export const time = (iso: string | Date) => `${parts(iso).hour}:${parts(iso).minute}`
export const dayLong = (iso: string | Date) => `${parts(iso).weekday} ${parts(iso).day} ${parts(iso).month}`
export const dayMonth = (iso: string) => `${parts(iso).day} ${parts(iso).month.slice(0, 3)}`
export function dayMonthLong(iso: string, now: string | Date = new Date()): string {
  const p = parts(iso)
  return `${p.day} ${p.month}${p.year === parts(now).year ? '' : ` ${p.year}`}`
}
export const monthName = (month: string) => parts(`${month}-15`).month

export const dayKey = (iso: string | Date) =>
  new Intl.DateTimeFormat('en-CA', {
    timeZone: DUBLIN,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(instant(iso))

export function daysOf(month: string): string[] {
  const [y, m] = month.split('-').map(Number) as [number, number]
  const count = new Date(Date.UTC(y, m, 0)).getUTCDate()
  return Array.from({ length: count }, (_, i) => `${month}-${String(i + 1).padStart(2, '0')}`)
}

const daysAhead = (iso: string, now: string | Date) =>
  Math.round((Date.parse(`${dayKey(iso)}T12:00:00Z`) - Date.parse(`${dayKey(now)}T12:00:00Z`)) / DAY)
const NEAR: Record<number, string> = { [-1]: 'Yesterday', 0: 'Today', 1: 'Tomorrow' }

export function dayLabel(iso: string, now: string | Date): string {
  const days = daysAhead(iso, now)
  return NEAR[days] ?? (days < 0 && days > -7 ? parts(iso).weekday : dayLong(iso))
}

export function soon(iso: string, now: string | Date): string {
  const days = daysAhead(iso, now)
  return days === 0 || days === 1 ? NEAR[days]!.toLowerCase() : dayMonth(iso)
}

export const when = (iso: string, now: string | Date) =>
  `${NEAR[daysAhead(iso, now)] ?? dayMonth(iso)}, ${time(iso)}`
