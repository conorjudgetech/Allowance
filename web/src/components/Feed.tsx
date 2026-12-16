import { Fragment } from 'react'
import type { Request, Resource } from '../api/types'
import { dayLabel, time } from '../lib/dates'
import { euro } from '../lib/money'
import { mark, resourceNote } from '../lib/words'
import { Link } from '../app/router'
import { Chevron, Cross, KindTile } from './parts'

interface Props {
  requests: Request[]
  resources: Resource[]
  still?: boolean
}

export function Rows({ requests, resources, still = false }: Props) {
  const made = new Map(resources.map((x) => [x.request_id, x]))
  return (
    <ul className="list">
      {requests.map((r) => {
        const what = made.get(r.id) ?? r
        const { word, tone, struck } = mark(r)
        const row = (
          <>
            <KindTile kind={r.kind} />
            <div className="in">
              <div className="what">
                <p>{what.size_label}</p>
                <small className="num">
                  {r.agent_name} · {time(r.created_at)}
                </small>
              </div>
              <div className="end">
                <p className={struck ? 'num struck' : 'num'}>{euro(what.monthly_cents)}</p>
                {tone !== 'plain' && (
                  <p className={`mark ${tone}`}>
                    {tone === 'refused' && <Cross />}
                    {word}
                  </p>
                )}
              </div>
            </div>
          </>
        )
        return (
          <li key={r.id}>
            {still ? (
              <div className="row">{row}</div>
            ) : (
              <Link className="row" to={`/requests/${r.id}`}>
                {row}
              </Link>
            )}
          </li>
        )
      })}
    </ul>
  )
}

export function Feed({ requests, resources, now }: Props & { now: number }) {
  const days = new Map<string, Request[]>()
  for (const r of requests) {
    const label = dayLabel(r.created_at, new Date(now))
    days.set(label, [...(days.get(label) ?? []), r])
  }
  return [...days].map(([label, asked]) => (
    <Fragment key={label}>
      <h2 className="dayname">{label}</h2>
      <Rows requests={asked} resources={resources} />
    </Fragment>
  ))
}

export const ResourceRow = ({ x, now }: { x: Resource; now: number }) => (
  <Link className="row" to={`/resources/${x.id}`}>
    <KindTile kind={x.kind} />
    <div className="in">
      <div className="what">
        <p>{x.name}</p>
        <small className="num">{resourceNote(x, now)}</small>
      </div>
      <p className="num">{euro(x.monthly_cents)}</p>
      <Chevron />
    </div>
  </Link>
)
