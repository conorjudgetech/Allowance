import type { Owner, Resource } from '../api/types'
import { api } from '../api/client'
import { withStepUp } from '../api/passkeys'
import { when } from '../lib/dates'
import { stoppedLine } from '../lib/words'
import { Problem, Tile } from '../components/parts'
import { useAction } from './action'

export function Stopped({ owner, resources, now }: { owner: Owner; resources: Resource[]; now: number }) {
  const { busy, problem, run } = useAction()
  const at = owner.frozen_at ?? new Date(now).toISOString()
  const deleting = resources.filter((x) => !x.released_at && x.status !== 'FAILED').length
  const deleted = resources.filter(
    (x) => x.released_at && Date.parse(x.released_at) >= Date.parse(at) - 1000,
  ).length
  return (
    <section className="card" aria-label="All agents stopped">
      <div className="needs">
        <Tile icon="stop" tone="stop" />
        <p className="text">
          <b>All agents stopped</b>
          <span className="more num">{when(at, new Date(now))}</span>
          <span className="more num">{stoppedLine(deleting, deleted)}</span>
        </p>
        <button
          type="button"
          className="pill"
          disabled={busy}
          onClick={run(() => withStepUp((assertion) => api.stop(false, assertion), true))}
        >
          Restart
        </button>
      </div>
      <Problem text={problem} />
    </section>
  )
}
