import { useState } from 'react'
import { api } from '../api/client'
import { useLive, useNow } from '../api/live'
import { when } from '../lib/dates'
import { euro } from '../lib/money'
import { keepLabel, resourceNote } from '../lib/words'
import { ResourceRow } from '../components/Feed'
import { Back, Confirm, Problem } from '../components/parts'
import { useAction } from './action'
import { navigate } from './router'

export function Resources() {
  const { data: all, error } = useLive(api.resources, 'resources')
  const now = useNow()
  const running = all?.filter((x) => !x.released_at && x.status !== 'FAILED') ?? []
  return (
    <>
      <main className="page" aria-busy={!all && !error}>
        <header className="top">
          <h1 className="title">Resources</h1>
        </header>
        {error && <p className="error">{error.message}</p>}
        {all && (
          <p className="sub num">
            {running.length
              ? `${euro(running.reduce((t, x) => t + x.monthly_cents, 0))} a month`
              : 'Nothing is running.'}
          </p>
        )}
        {running.length > 0 && (
          <ul className="list spaced">
            {running.map((x) => (
              <li key={x.id}>
                <ResourceRow x={x} now={now} />
              </li>
            ))}
          </ul>
        )}
      </main>
    </>
  )
}

export function ResourcePage({ id }: { id: string }) {
  const { data: all, error } = useLive(api.resources, 'resources')
  const agents = useLive(api.agents, 'agents').data
  const now = useNow()
  const [sure, setSure] = useState(false)
  const { busy, problem, run } = useAction()
  const x = all?.find((r) => r.id === id)
  if (!x)
    return (
      <main className="page" aria-busy={!all && !error}>
        <header className="top">
          <Back to="/resources">Resources</Back>
        </header>
        {(all || error) && <p className="error">{error?.message ?? 'Resource not found.'}</p>}
      </main>
    )
  const runs = x.status === 'RUNNING'
  const days = agents?.find((a) => a.id === x.agent_id)?.rules.lease_days ?? 7
  const date = new Date(now)
  const first = runs
    ? ['Deletes', when(x.lease_until, date)]
    : x.released_at
      ? ['Deleted', when(x.released_at, date)]
      : ['Now', resourceNote(x, now)]
  return (
    <>
      <main className="page">
        <header className="top">
          <Back to="/resources">Resources</Back>
        </header>
        <h1 className="title">{x.name}</h1>
        <p className="sub">{x.size_label}</p>
        <p className="figure loose num">
          {euro(x.monthly_cents)} <small>a month</small>
        </p>
        <ul className="facts" aria-label={`About ${x.name}`}>
          <li>
            <span>{first[0]}</span>
            <span className="value num">{first[1]}</span>
          </li>
          <li>
            <span>{runs ? 'So far' : 'Cost'}</span>
            <span className="value num">{euro(x.cost_so_far_cents)}</span>
          </li>
          <li>
            <span>Requested by</span>
            <span className="value">{x.agent_name}</span>
          </li>
        </ul>
        {!sure && <Problem text={problem} />}
        {runs && (
          <div className="actions">
            <button type="button" className="btn white" disabled={busy} onClick={run(() => api.keep(x.id))}>
              {keepLabel(days, now)}
            </button>
            <button type="button" className="btn white danger" onClick={() => setSure(true)}>
              Delete now
            </button>
          </div>
        )}
      </main>
      {sure && (
        <Confirm
          title={`Delete ${x.name}?`}
          text="This deletes it in Azure and cannot be undone."
          yes="Delete"
          busy={busy}
          problem={problem}
          onYes={run(async () => (await api.letGo(x.id), navigate('/resources')))}
          onNo={() => setSure(false)}
        />
      )}
    </>
  )
}
