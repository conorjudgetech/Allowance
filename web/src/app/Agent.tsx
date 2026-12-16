import { useState, type ChangeEvent } from 'react'
import type { Agent, AgentKey, Kind, Rules } from '../api/types'
import { api, API_URL, rulesOf } from '../api/client'
import { useLive } from '../api/live'
import { stepUp, withStepUp } from '../api/passkeys'
import { euro, euroShort } from '../lib/money'
import { draftOf, KINDS, loosens, read, type Draft } from '../lib/rules'
import { hidden, KIND_MANY, mcpCommand, pausedWhy, percent } from '../lib/words'
import { Back, Bar, Confirm, Problem, Problems, Tile } from '../components/parts'
import { useAction } from './action'
import { navigate } from './router'

const FIRST: Rules = {
  ...{ monthly_limit_cents: 5000, per_resource_limit_cents: 2000, ask_above_cents: 1000 },
  ...{ kinds: ['server', 'database'], lease_days: 7, max_per_hour: 10 },
}
const command = (key: AgentKey) => key.command || mcpCommand(key.token, API_URL || location.origin)

export function AgentPage({ id }: { id: string }) {
  const { data: agents, error } = useLive(api.agents, 'agents')
  const spending = useLive(api.spending, 'spending').data
  const [key, setKey] = useState<AgentKey | null>(null)
  const [asking, ask] = useState<'key' | 'remove' | null>(null)
  const { busy, problem, run } = useAction()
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
  if (key)
    return (
      <Connect
        name={agent.name}
        text={command(key)}
        secret={key.token}
        hint="Paste this in Terminal."
        onDone={() => setKey(null)}
      />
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
        {agent.paused && (
          <section className="card needs" aria-label="Paused">
            <Tile icon="pause" />
            <p className="text">
              <b>Paused</b>
              <span className="more">{pausedWhy(agent)}</span>
            </p>
            <button
              type="button"
              className="pill"
              disabled={busy}
              onClick={run(async () => api.resume(agent.id, await stepUp()))}
            >
              Resume
            </button>
          </section>
        )}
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
        {!asking && <Problem text={problem} />}
        <div className="actions">
          <button type="button" className="btn white" onClick={() => ask('key')}>
            New key
          </button>
          <button type="button" className="btn white danger" onClick={() => ask('remove')}>
            Remove agent
          </button>
        </div>
      </main>
      {asking === 'key' && (
        <Confirm
          title={`New key for ${agent.name}?`}
          text="The current key stops working."
          yes="New key"
          busy={busy}
          problem={problem}
          onYes={run(async () => (setKey(await api.newKey(agent.id)), ask(null)))}
          onNo={() => ask(null)}
        />
      )}
      {asking === 'remove' && (
        <Confirm
          title={`Remove ${agent.name}?`}
          text="Its key stops working. Its resources run until they are deleted."
          yes="Remove"
          busy={busy}
          problem={problem}
          onYes={run(async () => (await api.removeAgent(agent.id), navigate('/agents')))}
          onNo={() => ask(null)}
        />
      )}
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

export function AddAgent() {
  const [name, setName] = useState('')
  const [draft, setDraft] = useState(() => draftOf(FIRST))
  const [made, setMade] = useState<{ agent: Agent; key: AgentKey } | null>(null)
  const { busy, problem, run } = useAction()
  const { rules, errors } = read(draft, FIRST)
  if (made)
    return (
      <Connect
        name={made.agent.name}
        text={command(made.key)}
        secret={made.key.token}
        hint="Paste this in Terminal."
        onDone={() => navigate(`/agents/${made.agent.id}`)}
      />
    )
  const add = run(async () => {
    const agent = await withStepUp((assertion) => api.addAgent(name.trim(), rules, assertion), true)
    setMade({ agent, key: await api.newKey(agent.id) })
  })
  return (
    <main className="page bare">
      <header className="top">
        <Back to="/agents">Agents</Back>
      </header>
      <h1 className="title">Add an agent</h1>
      <form onSubmit={(e) => (e.preventDefault(), void add())}>
        <label className="field spaced">
          Name
          <input
            value={name}
            required
            maxLength={40}
            placeholder="Claude Code"
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <h2 className="label">Rules</h2>
        <RuleRows draft={draft} onDraft={setDraft} />
        <Problems lines={[problem, ...errors]} />
        <div className="actions">
          <button className="btn primary" disabled={busy || errors.length > 0}>
            Continue
          </button>
        </div>
      </form>
    </main>
  )
}

export function Connect(props: {
  name: string
  text: string
  secret: string
  hint: string
  onDone: () => void
}) {
  const [copied, setCopied] = useState(false)
  const [shown, setShown] = useState(!navigator.clipboard)
  const copy = () =>
    void navigator.clipboard.writeText(props.text).then(
      () => setCopied(true),
      () => setShown(true),
    )
  return (
    <main className="page bare">
      <h1 className="title spaced">Connect {props.name}</h1>
      <p className="sub">{props.hint}</p>
      <code className="code">{shown ? props.text : hidden(props.text, props.secret)}</code>
      <p className="note">
        {shown
          ? 'Copy it now. It is not shown again.'
          : 'Copy it now. It is hidden here and not shown again.'}
      </p>
      <div className="actions">
        {!shown && (
          <button type="button" className="btn primary" onClick={copy}>
            {copied ? 'Copied' : 'Copy'}
          </button>
        )}
        <button type="button" className="btn white" onClick={props.onDone}>
          Done
        </button>
      </div>
    </main>
  )
}
