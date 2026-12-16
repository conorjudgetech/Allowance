import type { Spending as Month } from '../api/types'
import { api } from '../api/client'
import { useLive, useNow } from '../api/live'
import { dayKey, dayLong, dayMonth, daysOf, monthName, time } from '../lib/dates'
import { euro, euroShort } from '../lib/money'
import { creditLine, forecastLine, percent, usedLine } from '../lib/words'
import { Rows } from '../components/Feed'
import { Back, Bar, Brand } from '../components/parts'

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

export function Display() {
  const owner = useLive(api.owner, 'owner').data
  const agents = useLive(api.agents, 'agents').data
  const requests = useLive(api.requests, 'requests').data
  const resources = useLive(api.resources, 'resources').data
  const s = useLive(api.spending, 'spending').data
  const now = new Date(useNow())
  if (!owner || !agents || !requests || !resources || !s) return <main className="display" aria-busy="true" />
  const used = percent(s.running_monthly_cents, owner.monthly_cap_cents)
  const running = (id: string) => s.per_agent.find((p) => p.agent_id === id)?.running_monthly_cents ?? 0
  return (
    <main className="display">
      <header className="top">
        <Brand />
        <p className="clock num">
          {dayLong(now)}, {time(now)}
        </p>
      </header>
      {owner.frozen && (
        <p className="halt" role="status">
          All agents stopped
        </p>
      )}
      <div className="main">
        <section className="card use" aria-label="Running now">
          <h2 className="head">Running now</h2>
          <p className="figure num">{euro(s.running_monthly_cents)}</p>
          <Bar used={used} />
          <p className="under num">
            <span>of {euroShort(owner.monthly_cap_cents)} a month</span>
            <span>{used}%</span>
          </p>
        </section>
        <div className="halves">
          <section className="card mini" aria-label="Agents">
            <h2>Agents</h2>
            {agents.map((a) => (
              <p key={a.id}>
                {a.name}
                <small className="num">{usedLine(running(a.id), a.rules.monthly_limit_cents)}</small>
              </p>
            ))}
          </section>
          <section className="card mini" aria-label={monthName(s.month)}>
            <h2>{monthName(s.month)}</h2>
            <p className="num">
              {euro(s.spent_cents)} spent
              <small>{forecastLine(s)}</small>
            </p>
          </section>
        </div>
      </div>
      <section className="card latest" aria-label="Latest">
        <h2>Latest</h2>
        <Rows requests={requests.slice(0, 7)} resources={resources} still />
      </section>
    </main>
  )
}
