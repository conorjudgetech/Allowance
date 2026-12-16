import { useEffect, useState } from 'react'
import type { Request } from '../api/types'
import { api } from '../api/client'
import { useLive, useNow } from '../api/live'
import { approveWithPasskey } from '../api/passkeys'
import { when } from '../lib/dates'
import { euro } from '../lib/money'
import { asks, happened, mark, percent, takesTo, timeLeft } from '../lib/words'
import { ResourceRow } from '../components/Feed'
import { Bar, Clock, CloseButton, Cross, Problem, Sheet, Tile } from '../components/parts'
import { useAction } from './action'
import { navigate } from './router'

export const openedByItself = new Set<string>()

export function RequestSheet({ id }: { id: string }) {
  const { data: r, error } = useLive(() => api.request(id), `request:${id}`)
  const close = () => (openedByItself.delete(id), navigate('/'))
  const answered = !!r && r.status !== 'PENDING'
  useEffect(() => {
    if (answered && openedByItself.delete(id)) navigate('/')
  }, [answered, id])
  if (r) return r.status === 'PENDING' ? <Ask r={r} onClose={close} /> : <Answered r={r} onClose={close} />
  if (!error) return null
  return (
    <Sheet label="Request" onClose={close}>
      <div className="bar-top">
        <CloseButton onClose={close} />
      </div>
      <p className="text">{error.status === 404 ? 'Request not found.' : error.message}</p>
    </Sheet>
  )
}

function Ask({ r, onClose }: { r: Request; onClose: () => void }) {
  const cheaper = useLive(() => api.context(r.id), `context:${r.id}`).data?.cheaper
  const limit = useLive(api.agents, 'agents').data?.find((a) => a.id === r.agent_id)?.rules
    .monthly_limit_cents
  const used =
    useLive(api.spending, 'spending').data?.per_agent.find((p) => p.agent_id === r.agent_id)
      ?.running_monthly_cents ?? 0
  const sizes = useLive(api.catalogue, 'catalogue').data
  const now = useNow()
  const [smaller, setSmaller] = useState(false)
  const { busy, problem, run } = useAction()
  const chosen = smaller && cheaper ? cheaper : null
  const price = chosen?.monthly_cents ?? r.monthly_cents
  const about = (which: string, size: string) =>
    [which, sizes?.find((s) => s.kind === r.kind && s.size === size)?.specs].filter(Boolean).join(' · ')
  return (
    <Sheet label={`${r.agent_name} ${asks(r)}`} onClose={onClose}>
      <div className="bar-top">
        <p className="state waiting num">
          <Clock />
          {timeLeft(r.expires_at, now)}
        </p>
        <CloseButton onClose={onClose} />
      </div>
      <Tile icon="agent" />
      <h1>{r.agent_name}</h1>
      <p className="sub">{asks(r)}</p>
      {cheaper ? (
        <div className="switch" role="group" aria-label="Size">
          <button type="button" aria-pressed={!smaller} onClick={() => setSmaller(false)}>
            {r.size}
            <small>{about('Asked', r.size)}</small>
          </button>
          <button type="button" aria-pressed={smaller} onClick={() => setSmaller(true)}>
            {cheaper.size}
            <small>{about('Smaller', cheaper.size)}</small>
          </button>
        </div>
      ) : (
        <p className="text">{about(r.size_label, r.size)}</p>
      )}
      <p className="price num">
        {euro(price)} <small>a month</small>
      </p>
      {limit !== undefined && (
        <>
          <Bar used={percent(used, limit)} more={percent(price, limit)} />
          <p className="note num">{takesTo(r.agent_name, used + price, limit)}</p>
        </>
      )}
      {r.reason.trim() && <p className="said">“{r.reason.trim()}”</p>}
      <Problem text={problem} />
      {typeof window.PublicKeyCredential !== 'function' && (
        <p className="text">This browser cannot use a passkey. Approve on your phone.</p>
      )}
      <div className="pair">
        <button
          type="button"
          className="btn"
          disabled={busy}
          onClick={run(async () => (await api.decline(r.id), onClose()))}
        >
          Decline
        </button>
        <button
          type="button"
          className="btn primary"
          disabled={busy || typeof window.PublicKeyCredential !== 'function'}
          onClick={run(async () => (await approveWithPasskey(r.id, chosen?.size), onClose()))}
        >
          Approve
        </button>
      </div>
    </Sheet>
  )
}

function Answered({ r, onClose }: { r: Request; onClose: () => void }) {
  const made = useLive(api.resources, 'resources').data?.find((x) => x.request_id === r.id)
  const stoppedAt = useLive(api.owner, 'owner').data?.frozen_at
  const now = useNow()
  const { word, tone, struck } = mark(r)
  const what = made ?? r
  const why = [...r.reasons.map((x) => x.message), happened(r, made, stoppedAt)].filter(Boolean)
  return (
    <Sheet label={what.size_label} onClose={onClose}>
      <div className="bar-top">
        <p className={`state ${tone}`}>
          {tone === 'refused' && <Cross size={13} />}
          {word}
        </p>
        <CloseButton onClose={onClose} />
      </div>
      <Tile icon={r.kind} />
      <h1>{what.size_label}</h1>
      <p className="sub num">
        {r.agent_name} · <span className={struck ? 'struck' : undefined}>{euro(what.monthly_cents)}</span> a
        month
      </p>
      {why.length > 0 && (
        <ul className="why" aria-label="Why">
          {why.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      {r.reason.trim() && <p className="said">“{r.reason.trim()}”</p>}
      <p className="note num">
        {when(r.created_at, new Date(now))} · {r.name} · {what.size}
      </p>
      {made && (
        <ul className="list">
          <li>
            <ResourceRow x={made} now={now} />
          </li>
        </ul>
      )}
    </Sheet>
  )
}
