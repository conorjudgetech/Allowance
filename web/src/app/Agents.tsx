import { useState } from 'react'
import { api } from '../api/client'
import { useLive, useNow } from '../api/live'
import { stopLine, usedLine } from '../lib/words'
import { Chevron, Confirm, Tile } from '../components/parts'
import { useAction } from './action'
import { Stopped } from './Stopped'
import { Link } from './router'

export function Agents() {
  const { data: agents, error } = useLive(api.agents, 'agents')
  const owner = useLive(api.owner, 'owner').data
  const resources = useLive(api.resources, 'resources').data
  const spending = useLive(api.spending, 'spending').data
  const now = useNow()
  const [sure, setSure] = useState(false)
  const { busy, problem, run } = useAction()
  const running = (id: string) =>
    spending?.per_agent.find((p) => p.agent_id === id)?.running_monthly_cents ?? 0
  return (
    <>
      <main className="page" aria-busy={!agents && !error}>
        <header className="top">
          <h1 className="title">Agents</h1>
          <Link className="act" to="/agents/new">
            Add
          </Link>
        </header>
        {error && <p className="error">{error.message}</p>}
        {owner?.frozen && <Stopped owner={owner} resources={resources ?? []} now={now} />}
        {agents?.length === 0 && <p className="card empty">No agents yet.</p>}
        {agents && agents.length > 0 && (
          <ul className="list spaced">
            {agents.map((a) => (
              <li key={a.id}>
                <Link className="row" to={`/agents/${a.id}`}>
                  <Tile icon="agent" small />
                  <div className="in">
                    <div className="what">
                      <p>{a.name}</p>
                      <small className={a.paused ? 'paused' : 'num'}>
                        {a.paused ? 'Paused' : usedLine(running(a.id), a.rules.monthly_limit_cents)}
                      </small>
                    </div>
                    <Chevron />
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        )}
        {owner && !owner.frozen && agents && agents.length > 0 && (
          <div className="actions">
            <button type="button" className="btn white danger" onClick={() => setSure(true)}>
              Stop all agents
            </button>
          </div>
        )}
      </main>
      {sure && (
        <Confirm
          title="Stop all agents?"
          text={stopLine(resources?.filter((x) => x.status === 'RUNNING').length ?? 0)}
          yes="Stop all"
          busy={busy}
          problem={problem}
          onYes={run(async () => (await api.stop(true), setSure(false)))}
          onNo={() => setSure(false)}
        />
      )}
    </>
  )
}
