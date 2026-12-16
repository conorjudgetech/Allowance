import type { Spending as Month } from '../api/types'
import { api } from '../api/client'
import { useLive, useNow } from '../api/live'
import { dayKey, dayMonth, daysOf, monthName } from '../lib/dates'
import { euro } from '../lib/money'
import { creditLine, forecastLine } from '../lib/words'
import { Back } from '../components/parts'

export function Spending() {
  const { data: s, error } = useLive(api.spending, 'spending')
  const now = useNow()
  return (
    <>
      <main className="page" aria-busy={!s && !error}>
        <header className="top">
          <Back to="/">Home</Back>
        </header>
        {error && <p className="error">{error.message}</p>}
        {s && (
          <>
            <h1 className="title">{monthName(s.month)}</h1>
            <p className="figure loose num">
              {euro(s.spent_cents)} <small>spent</small>
            </p>
            <p className="sub num">{forecastLine(s)}</p>
            <Days s={s} today={dayKey(new Date(now))} />
            <ul className="facts" aria-label="This month">
              {s.per_agent.map((p) => (
                <li key={p.agent_id}>
                  <span>{p.name}</span>
                  <span className="value num">{euro(p.spent_cents)}</span>
                </li>
              ))}
              <li>
                <span>Azure credit</span>
                <span className="value num">{creditLine(s, now)}</span>
              </li>
            </ul>
          </>
        )}
      </main>
    </>
  )
}

function Days({ s, today }: { s: Month; today: string }) {
  const spent = new Map(s.days.map((d) => [d.date, d.spent_cents]))
  const most = Math.max(1, ...s.days.map((d) => d.spent_cents))
  const days = daysOf(s.month)
  return (
    <figure className="card days">
      <div className="cols" aria-hidden="true">
        {days.map((d) => {
          const cents = spent.get(d) ?? 0
          return (
            <span
              key={d}
              className={d === today ? 'day today' : 'day'}
              title={`${dayMonth(d)}: ${euro(cents)}`}
            >
              {cents > 0 && <i style={{ height: `${(cents / most) * 100}%` }} />}
            </span>
          )
        })}
      </div>
      <p className="ends num" aria-hidden="true">
        <span>{dayMonth(days[0]!)}</span>
        <span>{dayMonth(days.at(-1)!)}</span>
      </p>
      <table className="sr-only">
        <caption>Spent each day in {monthName(s.month)}</caption>
        <tbody>
          {s.days.map((d) => (
            <tr key={d.date}>
              <th scope="row">{dayMonth(d.date)}</th>
              <td>{euro(d.spent_cents)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  )
}
