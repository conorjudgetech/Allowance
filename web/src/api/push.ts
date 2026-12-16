import { api } from './client'

type Buzz = 'no' | 'home-screen' | 'ask' | 'denied'

const iPhoneInBrowser = () =>
  /iPhone|iPad/.test(navigator.userAgent) && !matchMedia('(display-mode: standalone)').matches

export function canBuzz(): Buzz {
  if (import.meta.env.MODE === 'mock' || !('serviceWorker' in navigator)) return 'no'
  if (!('PushManager' in window)) return iPhoneInBrowser() ? 'home-screen' : 'no'
  if (Notification.permission === 'granted') return localStorage.getItem('allowance-push') ? 'no' : 'ask'
  return Notification.permission === 'denied' ? 'denied' : 'ask'
}

// See also: https://developer.mozilla.org/en-US/docs/Web/API/PushManager/subscribe#examples
export async function askToBuzz(): Promise<Buzz> {
  if ((await Notification.requestPermission()) !== 'granted') return 'denied'
  const [registration, { key }] = await Promise.all([navigator.serviceWorker.ready, api.vapidKey()])
  if (!key) return 'no'
  const subscription = await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: key,
  })
  await api.subscribePush(subscription.toJSON())
  localStorage.setItem('allowance-push', subscription.endpoint)
  return 'no'
}

export async function resubscribe(): Promise<void> {
  if (canBuzz() !== 'no' || !('PushManager' in window) || Notification.permission !== 'granted') return
  const registration = await navigator.serviceWorker.ready
  const subscription = await registration.pushManager.getSubscription()
  if (subscription) await api.subscribePush(subscription.toJSON())
  else localStorage.removeItem('allowance-push')
}

export function badge(waiting: number) {
  if ('setAppBadge' in navigator)
    void (waiting ? navigator.setAppBadge(waiting) : navigator.clearAppBadge()).catch(() => {})
}
