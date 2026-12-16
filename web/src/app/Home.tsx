import { useEffect, useState } from 'react'
import type { Agent, Me, Request } from '../api/types'
import { api } from '../api/client'
import { useLive, useNow } from '../api/live'
import { askToBuzz, badge, canBuzz, resubscribe } from '../api/push'
import { euro, euroShort } from '../lib/money'
import { initial, pausedWhy, percent, timeLeft } from '../lib/words'
import { Feed } from '../components/Feed'
import { Bar, Brand, Chevron, Tile } from '../components/parts'
import { Stopped } from './Stopped'
import { Link } from './router'

export function Home({ me }: { me: Me }) {
  const owner = useLive(api.owner, 'owner')
  const agents = useLive(api.agents, 'agents')
  const requests = useLive(api.requests, 'requests')
  const resources = useLive(api.resources, 'resources')
  const spending = useLive(api.spending, 'spending')
  const now = useNow()
  const waiting = requests.data?.filter((r) => r.status === 'PENDING') ?? []
  useEffect(() => badge(waiting.length), [waiting.length])
  const [o, a, r, x, s] = [owner.data, agents.data, requests.data, resources.data, spending.data]
  if (!o || !a || !r || !x || !s) {
    const error = owner.error ?? agents.error ?? requests.error ?? resources.error ?? spending.error
    return (
      <main className="page" aria-busy={!error}>
        {error && <p className="error">{error.message}</p>}
      </main>
    )
  }
  const used = percent(s.running_monthly_cents, o.monthly_cap_cents)
  return (
    <>
      <main className="page home">
        <header className="top">
          <Brand />
          <h1 className="title wide">Home</h1>
          <Link className="avatar" to="/account" aria-label="Account">
            {initial(me.display_name)}
          </Link>
        </header>
        <div className="split">
          <div className="now">
            {o.frozen && <Stopped owner={o} resources={x} now={now} />}
            {a.length === 0 && (
              <Link className="card needs" to="/agents/new">
                <Tile icon="agent" />
                <span className="text">
                  <b>Add an agent</b>
                  <span className="more">Give Claude Code a spending limit.</span>
                </span>
                <Chevron />
              </Link>
            )}
            {waiting.map((asked) => (
              <Waiting key={asked.id} r={asked} now={now} />
            ))}
            {a
              .filter((agent) => agent.paused)
              .map((agent) => (
                <Paused key={agent.id} agent={agent} />
              ))}
            <Notify />
            <Link className="card use" to="/spending">
              <span className="head">
                Running now
                <Chevron />
              </span>
              <span className="figure num">{euro(s.running_monthly_cents)}</span>
              <Bar used={used} />
              <span className="under num">
                <span>of {euroShort(o.monthly_cap_cents)} a month</span>
                <span>{used}%</span>
              </span>
            </Link>
          </div>
          <div className="feed">
            <Feed requests={r} resources={x} now={now} />
          </div>
        </div>
      </main>
    </>
  )
}

const Waiting = ({ r, now }: { r: Request; now: number }) => (
  <Link className="card needs" to={`/requests/${r.id}`}>
    <Tile icon="agent" />
    <span className="text">
      <small>{r.agent_name} asks for</small>
      <b>{r.size_label}</b>
      <span className="more num">{euro(r.monthly_cents)} a month</span>
    </span>
    <span className="side">
      <span className="pill">Review</span>
      <span className="remaining num">{timeLeft(r.expires_at, now)}</span>
    </span>
  </Link>
)

const Paused = ({ agent }: { agent: Agent }) => (
  <Link className="card needs" to={`/agents/${agent.id}`}>
    <Tile icon="pause" />
    <span className="text">
      <b>{agent.name} is paused</b>
      <span className="more">{pausedWhy(agent)}</span>
    </span>
    <Chevron />
  </Link>
)

function Notify() {
  const [state, setState] = useState(canBuzz)
  useEffect(() => {
    void resubscribe()
      .then(() => setState(canBuzz()))
      .catch(() => {})
  }, [])
  if (state !== 'ask' && state !== 'home-screen') return null
  return (
    <section className="card needs" aria-label="Notifications">
      <Tile icon="bell" />
      <p className="text">
        <b>{state === 'ask' ? 'Turn on notifications' : 'Add Allowance to your Home Screen'}</b>
        <span className="more">
          {state === 'ask'
            ? 'Get notified when a request needs approval.'
            : 'Tap Share, then Add to Home Screen, to get notifications.'}
        </span>
      </p>
      {state === 'ask' && (
        <button type="button" className="pill" onClick={() => void askToBuzz().then(setState)}>
          Turn on
        </button>
      )}
    </section>
  )
}
