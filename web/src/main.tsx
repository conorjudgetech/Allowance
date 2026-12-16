import './styles/app.css'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './app/App'
import { navigate } from './app/router'

async function start() {
  if (import.meta.env.MODE === 'mock') {
    await (await import('./mock/browser')).startMock()
  } else if ('serviceWorker' in navigator && import.meta.env.PROD) {
    void navigator.serviceWorker.register('/sw.js')
    navigator.serviceWorker.addEventListener('message', (e: MessageEvent<{ open?: string }>) => {
      if (e.data?.open) navigate(e.data.open)
    })
  }
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
}

void start()
