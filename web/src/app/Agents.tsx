import { api } from '../api/client'
import { useLive } from '../api/live'
import { usedLine } from '../lib/words'
import { Chevron, Tile } from '../components/parts'
import { Link } from './router'

export function Agents() {
  const { data: agents, error } = useLive(api.agents, 'agents')
  const spending = useLive(api.spending, 'spending').data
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
      </main>
    </>
  )
}
