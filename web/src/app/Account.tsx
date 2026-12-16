import { useState } from 'react'
import type { DeviceToken, Me, Owner } from '../api/types'
import { api } from '../api/client'
import { useLive, useNow } from '../api/live'
import { whatWentWrong, withStepUp } from '../api/passkeys'
import { askToBuzz, canBuzz } from '../api/push'
import { when } from '../lib/dates'
import { euroShort, parseEuro } from '../lib/money'
import { Problem, Problems, Tile } from '../components/parts'
import { useAction } from './action'
import { Connect } from './Agent'
import { Link } from './router'

export function Account({ me }: { me: Me }) {
  const { data: owner, error } = useLive(api.owner, 'owner')
  const [made, setMade] = useState<DeviceToken | null>(null)
  const [problem, setProblem] = useState('')
  const signOut = () =>
    void api.signOut().then(
      () => location.assign('/'),
      (e: unknown) => setProblem(whatWentWrong(e)),
    )
  if (made)
    return (
      <Connect
        name={made.device.name}
        text={made.token}
        secret={made.token}
        hint="Put this key in /etc/allowance-pi.env on the Pi as ALLOWANCE_DEVICE_TOKEN."
        onDone={() => setMade(null)}
      />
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
      <StopButtons onMade={setMade} />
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
        <Notifications />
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

function Notifications() {
  const [state, setState] = useState(canBuzz)
  const on = state === 'no' && 'Notification' in window && Notification.permission === 'granted'
  const words = on
    ? 'On'
    : { no: 'Not in this browser', denied: 'Off in Settings', 'home-screen': 'Add to Home Screen first' }[
        state as 'no' | 'denied' | 'home-screen'
      ]
  return (
    <div>
      <span>Notifications</span>
      {state === 'ask' ? (
        <button type="button" className="pill" onClick={() => void askToBuzz().then(setState)}>
          Turn on
        </button>
      ) : (
        <span className="value">{words}</span>
      )}
    </div>
  )
}

function StopButtons({ onMade }: { onMade: (made: DeviceToken) => void }) {
  const { data: buttons } = useLive(api.devices, 'devices')
  const [name, setName] = useState('')
  const now = new Date(useNow())
  const { busy, problem, run } = useAction()
  return (
    <section aria-label="Stop buttons">
      <h2 className="label">Stop buttons</h2>
      {buttons && buttons.length > 0 && (
        <ul className="list">
          {buttons.map((b) => (
            <li key={b.id}>
              <div className="row">
                <Tile icon="stop" small tone="stop" />
                <div className="in">
                  <div className="what">
                    <p>{b.name}</p>
                    <small className="num">
                      {b.last_seen_at ? `Last seen ${when(b.last_seen_at, now)}` : 'Not pressed yet'}
                    </small>
                  </div>
                  <button
                    type="button"
                    className="act"
                    disabled={busy}
                    aria-label={`Remove ${b.name}`}
                    onClick={run(() => api.removeDevice(b.id))}
                  >
                    Remove
                  </button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
      <form
        className="add"
        onSubmit={(e) => (
          e.preventDefault(),
          void run(async () => (onMade(await api.addDevice(name.trim())), setName('')))()
        )}
      >
        <label className="field">
          New stop button
          <input
            value={name}
            required
            maxLength={40}
            placeholder="Desk button"
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <button className="btn white" disabled={busy}>
          Add
        </button>
      </form>
      <p className="note">Stops every agent and deletes their resources. Only you can restart them.</p>
      <Problem text={problem} />
    </section>
  )
}
