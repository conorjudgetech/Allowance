import type { Me } from '../api/types'
import { initial } from '../lib/words'
import { Brand } from '../components/parts'
import { Link } from './router'

export function Home({ me }: { me: Me }) {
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
          <div className="now"></div>
        </div>
      </main>
    </>
  )
}
