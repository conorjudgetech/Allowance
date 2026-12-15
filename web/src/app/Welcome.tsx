import { useState } from 'react'
import { signIn, signUp } from '../api/passkeys'
import { Logo, Problem } from '../components/parts'
import { useAction } from './action'

export function Welcome() {
  const [name, setName] = useState('')
  const { busy, problem, run } = useAction()
  return (
    <main className="page bare welcome">
      <h1 className="brand">
        <Logo size={26} />
        Allowance
      </h1>
      <p className="lede">Spending limits for AI agents.</p>
      <form onSubmit={(e) => (e.preventDefault(), void run(() => signUp(name.trim()))())}>
        <label className="field">
          Your name
          <input
            value={name}
            required
            maxLength={60}
            autoComplete="given-name"
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <div className="actions">
          <button className="btn primary" disabled={busy}>
            Create account
          </button>
          <button type="button" className="btn white" disabled={busy} onClick={run(signIn)}>
            Sign in
          </button>
        </div>
      </form>
      <Problem text={problem} />
      <p className="note">Sign in and approve requests with a passkey.</p>
    </main>
  )
}
