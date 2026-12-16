import { useSyncExternalStore, type AnchorHTMLAttributes } from 'react'

const listeners = new Set<() => void>()
const notify = () => listeners.forEach((fn) => fn())
window.addEventListener('popstate', notify)

export function navigate(to: string) {
  if (to !== location.pathname + location.search) history.pushState(null, '', to)
  document.documentElement.scrollTop = 0
  notify()
}

const subscribe = (fn: () => void) => (listeners.add(fn), () => void listeners.delete(fn))
// See also: https://react.dev/reference/react/useSyncExternalStore#subscribing-to-a-browser-api
export const usePath = () => useSyncExternalStore(subscribe, () => location.pathname)
export const useDisplay = () =>
  useSyncExternalStore(subscribe, () => new URLSearchParams(location.search).get('display') === '1')

export function Link({ to, ...rest }: AnchorHTMLAttributes<HTMLAnchorElement> & { to: string }) {
  return (
    <a
      href={to}
      {...rest}
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return
        e.preventDefault()
        navigate(to)
      }}
    />
  )
}
