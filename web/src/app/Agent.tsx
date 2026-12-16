import { useState, type ChangeEvent } from 'react'
import type { Agent, Kind } from '../api/types'
import { api, rulesOf } from '../api/client'
import { useLive } from '../api/live'
import { withStepUp } from '../api/passkeys'
import { euro, euroShort } from '../lib/money'
import { draftOf, KINDS, loosens, read, type Draft } from '../lib/rules'
import { KIND_MANY, percent } from '../lib/words'
import { Back, Bar, Problems } from '../components/parts'
import { useAction } from './action'

export function AgentPage({ id }: { id: string }) {
  const { data: agents, error } = useLive(api.agents, 'agents')
  const spending = useLive(api.spending, 'spending').data
  const agent = agents?.find((a) => a.id === id)
  if (!agent)
    return (
      <main className="page" aria-busy={!agents && !error}>
        <header className="top">
          <Back to="/agents">Agents</Back>
        </header>
        {(agents || error) && <p className="error">{error?.message ?? 'Agent not found.'}</p>}
      </main>
    )
  const limit = agent.rules.monthly_limit_cents
  const running = spending?.per_agent.find((p) => p.agent_id === id)?.running_monthly_cents ?? 0
  return (
    <>
      <main className="page">
        <header className="top">
          <Back to="/agents">Agents</Back>
        </header>
        <h1 className="title">{agent.name}</h1>
        <section className="card use" aria-label="Running now">
          <h2 className="head">Running now</h2>
          <p className="figure num">{euro(running)}</p>
          <Bar used={percent(running, limit)} />
          <p className="under num">
            <span>of {euroShort(limit)} a month</span>
            <span>{percent(running, limit)}%</span>
          </p>
        </section>
        <RulesForm key={JSON.stringify(agent.rules)} agent={agent} />
      </main>
    </>
  )
}

function RulesForm({ agent }: { agent: Agent }) {
  const saved = rulesOf(agent.rules)
  const [draft, setDraft] = useState(() => draftOf(saved))
  const { busy, problem, run } = useAction()
  const { rules, errors } = read(draft, saved)
  const changed = errors.length > 0 || JSON.stringify(rules) !== JSON.stringify(saved)
  const save = run(() =>
    withStepUp((assertion) => api.putRules(agent.id, rules, assertion), loosens(saved, rules)),
  )
  return (
    <form onSubmit={(e) => (e.preventDefault(), changed && !errors.length && void save())}>
      <h2 className="label">Rules</h2>
      <RuleRows draft={draft} onDraft={setDraft} />
      <Problems lines={[problem, ...errors]} />
      {changed && (
        <div className="pair actions">
          <button type="button" className="btn white" onClick={() => setDraft(draftOf(saved))}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || errors.length > 0}>
            Save
          </button>
        </div>
      )}
    </form>
  )
}

const AMOUNTS = [
  ['monthly', 'Monthly limit'],
  ['ask', 'Ask me above'],
  ['per', 'Refuse above'],
] as const

function RuleRows({ draft, onDraft }: { draft: Draft; onDraft: (d: Draft) => void }) {
  const type = (field: 'monthly' | 'ask' | 'per' | 'days') => (e: ChangeEvent<HTMLInputElement>) =>
    onDraft({ ...draft, [field]: e.target.value })
  const toggle = (kind: Kind) =>
    onDraft({ ...draft, kinds: KINDS.filter((k) => (k === kind) !== draft.kinds.includes(k)) })
  return (
    <div className="facts">
      {AMOUNTS.map(([field, name]) => (
        <label key={field}>
          <span>{name}</span>
          <input className="num" inputMode="decimal" value={draft[field]} onChange={type(field)} />
        </label>
      ))}
      <div className="stack" role="group" aria-label="Can create">
        <span>Can create</span>
        <div className="chips">
          {KINDS.map((kind) => (
            <button
              key={kind}
              type="button"
              aria-pressed={draft.kinds.includes(kind)}
              onClick={() => toggle(kind)}
            >
              {KIND_MANY[kind]}
            </button>
          ))}
        </div>
      </div>
      <label>
        <span>Deletes after</span>
        <span className="unit">
          <input className="num" inputMode="numeric" value={draft.days} onChange={type('days')} />
          days
        </span>
      </label>
    </div>
  )
}
