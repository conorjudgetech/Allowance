import { useEffect } from 'react'
import { api } from '../api/client'
import { connectLive, onLive, useLive } from '../api/live'
import { Tabs } from '../components/parts'
import { navigate, useDisplay, usePath } from './router'
import { Account } from './Account'
import { AddAgent, AgentPage } from './Agent'
import { Agents } from './Agents'
import { Home } from './Home'
import { openedByItself, RequestSheet } from './Request'
import { ResourcePage, Resources } from './Resources'
import { Display, Spending } from './Spending'
import { Welcome } from './Welcome'

export function App() {
  const me = useLive(api.me, 'me')
  const path = usePath()
  const display = useDisplay() && path === '/spending'
  const who = me.data?.id
  useEffect(() => (who ? connectLive() : undefined), [who])
  useEffect(
    () =>
      display
        ? undefined
        : onLive((e) => {
            if (
              e.kind === 'request.created' &&
              e.request_id &&
              (e.status === 'PENDING' || e.outcome === 'ASK')
            ) {
              openedByItself.add(e.request_id)
              navigate(`/requests/${e.request_id}`)
            }
          }),
    [display],
  )
  if (!me.data)
    return me.error?.status === 401 ? (
      <Welcome />
    ) : (
      <main className="page" aria-busy={!me.error}>
        {me.error && <p className="error">{me.error.message}</p>}
      </main>
    )
  const [, page = '', id] = path.split('/')
  if (display) return <Display />
  const asked = (page === 'requests' || page === 'approve') && id
  const screen =
    page === 'resources' ? (
      id ? (
        <ResourcePage id={id} />
      ) : (
        <Resources />
      )
    ) : page === 'agents' ? (
      id === 'new' ? (
        <AddAgent />
      ) : id ? (
        <AgentPage id={id} />
      ) : (
        <Agents />
      )
    ) : page === 'spending' ? (
      <Spending />
    ) : page === 'account' ? (
      <Account me={me.data} />
    ) : (
      <Home me={me.data} />
    )
  return (
    <>
      {screen}
      <Tabs name={me.data.display_name} />
      {asked && <RequestSheet key={asked} id={asked} />}
    </>
  )
}
