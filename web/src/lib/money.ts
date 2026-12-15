const grouping = new Intl.NumberFormat('en-IE')

function split(cents: number): [sign: string, euros: string, rest: string] {
  const a = Math.abs(cents)
  return [cents < 0 ? '-' : '', grouping.format(Math.floor(a / 100)), String(a % 100).padStart(2, '0')]
}

export function amount(cents: number): string {
  const [sign, euros, rest] = split(cents)
  return `${sign}${euros}.${rest}`
}

export function euro(cents: number): string {
  const [sign, euros, rest] = split(cents)
  return `${sign}€${euros}.${rest}`
}

export function euroShort(cents: number): string {
  const [sign, euros, rest] = split(cents)
  return rest === '00' ? `${sign}€${euros}` : `${sign}€${euros}.${rest}`
}

export function parseEuro(text: string): number | null {
  const m = /^(-?)(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?$/.exec(text.replace(/\s/g, '').replace('€', ''))
  if (!m) return null
  const cents = Number(m[2]!.replaceAll(',', '')) * 100 + Number((m[3] ?? '').padEnd(2, '0'))
  return m[1] ? -cents : cents
}
