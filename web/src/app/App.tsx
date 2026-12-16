import { api } from '../api/client'
import { useLive } from '../api/live'
import { usePath } from './router'
import { Home } from './Home'
import { RequestSheet } from './Request'
import { Welcome } from './Welcome'

export function App() {
  const me = useLive(api.me, 'me')
  const path = usePath()
  if (!me.data)
    return me.error?.status === 401 ? (
      <Welcome />
    ) : (
      <main className="page" aria-busy={!me.error}>
        {me.error && <p className="error">{me.error.message}</p>}
      </main>
    )
  const [, page = '', id] = path.split('/')
  const asked = (page === 'requests' || page === 'approve') && id
  const screen = <Home me={me.data} />
  return (
    <>
      {screen}
      {asked && <RequestSheet key={asked} id={asked} />}
    </>
  )
}
