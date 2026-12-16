/// <reference lib="webworker" />
import { notificationFor, type PushPayload } from './lib/notify'

const sw = self as unknown as ServiceWorkerGlobalScope
const SHELL = 'allowance-shell-v2'

sw.addEventListener('install', (e) => {
  e.waitUntil(
    caches
      .open(SHELL)
      .then((cache) => cache.addAll(['/', '/manifest.webmanifest', '/icons/icon-192.png']))
      .then(() => sw.skipWaiting()),
  )
})

sw.addEventListener('activate', (e) => {
  e.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== SHELL).map((k) => caches.delete(k))))
      .then(() => sw.clients.claim()),
  )
})

sw.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url)
  if (e.request.method !== 'GET' || url.origin !== sw.location.origin) return
  if (e.request.mode === 'navigate') {
    e.respondWith(fetch(e.request).catch(async () => (await caches.match('/')) ?? Response.error()))
  } else if (url.pathname.startsWith('/assets/')) {
    e.respondWith(
      caches.match(e.request).then(
        (hit) =>
          hit ??
          fetch(e.request).then((res) => {
            const copy = res.clone()
            void caches.open(SHELL).then((cache) => cache.put(e.request, copy))
            return res
          }),
      ),
    )
  }
})

sw.addEventListener('push', (e) => {
  let payload: PushPayload
  try {
    payload = (e.data?.json() ?? {}) as PushPayload
  } catch {
    payload = { body: e.data?.text() ?? '' }
  }
  const note = notificationFor(payload)
  e.waitUntil(
    sw.registration.showNotification(note.title, {
      body: note.body,
      tag: note.tag,
      data: { url: note.url },
      icon: '/icons/icon-192.png',
    }),
  )
})

sw.addEventListener('notificationclick', (e) => {
  e.notification.close()
  const url = (e.notification.data as { url: string }).url
  e.waitUntil(
    sw.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(async (windows) => {
      const open = windows[0]
      if (!open) return void (await sw.clients.openWindow(url))
      open.postMessage({ open: url })
      await open.focus()
    }),
  )
})
