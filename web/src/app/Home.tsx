import type { Me } from '../api/types'
import { api } from '../api/client'
import { useLive, useNow } from '../api/live'
import { euro, euroShort } from '../lib/money'
import { initial, percent } from '../lib/words'
import { Feed } from '../components/Feed'
import { Bar, Brand, Chevron } from '../components/parts'
import { Link } from './router'

export function Home({ me }: { me: Me }) {
  const owner = useLive(api.owner, 'owner')
  const requests = useLive(api.requests, 'requests')
  const resources = useLive(api.resources, 'resources')
  const spending = useLive(api.spending, 'spending')
  const now = useNow()
  const [o, r, x, s] = [owner.data, requests.data, resources.data, spending.data]
  if (!o || !r || !x || !s) {
    const error = owner.error ?? requests.error ?? resources.error ?? spending.error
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
