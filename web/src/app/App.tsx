import { api } from '../api/client'
import { useLive } from '../api/live'
import { Home } from './Home'
import { Welcome } from './Welcome'

export function App() {
  const me = useLive(api.me, 'me')
  if (!me.data)
    return me.error?.status === 401 ? (
      <Welcome />
    ) : (
      <main className="page" aria-busy={!me.error}>
        {me.error && <p className="error">{me.error.message}</p>}
      </main>
    )
  const screen = <Home me={me.data} />
  return <>{screen}</>
}
