import { useState } from 'react'
import type { Me, Owner } from '../api/types'
import { api } from '../api/client'
import { useLive } from '../api/live'
import { whatWentWrong, withStepUp } from '../api/passkeys'
import { euroShort, parseEuro } from '../lib/money'
import { Problem, Problems } from '../components/parts'
import { useAction } from './action'
import { Link } from './router'

export function Account({ me }: { me: Me }) {
  const { data: owner, error } = useLive(api.owner, 'owner')
  const [problem, setProblem] = useState('')
  const signOut = () =>
    void api.signOut().then(
      () => location.assign('/'),
      (e: unknown) => setProblem(whatWentWrong(e)),
    )
  return (
    <main className="page bare" aria-busy={!owner && !error}>
      <header className="top">
        <h1 className="title">Account</h1>
        <Link className="act narrow" to="/">
          Done
        </Link>
      </header>
      {error && <p className="error">{error.message}</p>}
      {owner && <Settings key={owner.monthly_cap_cents} me={me} owner={owner} />}
      <Problem text={problem} />
      <div className="actions">
        <button type="button" className="btn white danger" onClick={signOut}>
          Sign out
        </button>
      </div>
    </main>
  )
}

function Settings({ me, owner }: { me: Me; owner: Owner }) {
  const [typed, setTyped] = useState(() => euroShort(owner.monthly_cap_cents))
  const { busy, problem, run } = useAction()
  const cap = parseEuro(typed)
  const error =
    cap === null
      ? 'Enter an amount, like €70.'
      : cap < 0 || cap > 100_000
        ? 'The limit must be from €0 to €1,000.'
        : ''
  const save = run(() =>
    withStepUp((assertion) => api.setCap(cap!, assertion), cap! > owner.monthly_cap_cents),
  )
  return (
    <form onSubmit={(e) => (e.preventDefault(), !error && void save())}>
      <div className="facts">
        <div>
          <span>Name</span>
          <span className="value">{me.display_name}</span>
        </div>
        <label>
          <span>Limit for all agents</span>
          <input
            className="num"
            inputMode="decimal"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
          />
        </label>
        <div>
          <span>Azure credit</span>
          <span className="value num">{euroShort(owner.credit_cents)} a month</span>
        </div>
      </div>
      <Problems lines={[problem, error]} />
      {cap !== owner.monthly_cap_cents && (
        <div className="pair actions">
          <button
            type="button"
            className="btn white"
            onClick={() => setTyped(euroShort(owner.monthly_cap_cents))}
          >
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !!error}>
            Save
          </button>
        </div>
      )}
    </form>
  )
}
