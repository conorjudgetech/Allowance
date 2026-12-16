import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { API_URL, ApiError } from './client'

export interface LiveEvent {
  kind?: string
  request_id?: string
  status?: string
  outcome?: string
}

const listeners = new Set<(e: LiveEvent) => void>()

export function onLive(fn: (e: LiveEvent) => void): () => void {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

export function fromServer(event: unknown): LiveEvent {
  const e = (event ?? {}) as { kind?: string; request_id?: string; payload?: object }
  return { ...e.payload, kind: e.kind, request_id: e.request_id }
}

const parse = (data: string): unknown => {
  try {
    return JSON.parse(data)
  } catch {
    return {}
  }
}

const KINDS = ['message', 'rules.changed', 'policy.changed'].concat(
  ['created', 'approved', 'declined', 'expired', 'cancelled', 'denied', 'failed', 'released'].map(
    (k) => `request.${k}`,
  ),
  ['created', 'running', 'kept', 'released', 'failed', 'expired', 'expiring'].map((k) => `resource.${k}`),
  ['frozen', 'unfrozen', 'updated'].map((k) => `owner.${k}`),
  ['created', 'updated', 'deleted', 'paused', 'resumed', 'token_rotated'].map((k) => `agent.${k}`),
)

export function connectLive(): () => void {
  if (typeof EventSource === 'undefined') return () => {}
  const source = new EventSource(`${API_URL}/v1/events`, { withCredentials: true })
  const handle = (m: MessageEvent<string>) => {
    const e = fromServer(parse(m.data))
    refresh({ ...e, kind: e.kind ?? m.type })
  }
  KINDS.forEach((k) => source.addEventListener(k, handle))
  let back = false
  source.addEventListener('open', () => (back ? refresh() : (back = true)))
  return () => source.close()
}

interface Entry {
  load: () => Promise<unknown>
  data?: unknown
  error?: ApiError
  shown: Set<() => void>
  fresh: boolean
  busy: boolean
  again: boolean
  timer?: ReturnType<typeof setTimeout>
  since?: number
}
const entries = new Map<string, Entry>()
const [QUIET, MOST] = [250, 1000]
const clock = () => performance.now()

export function forgetAll() {
  entries.forEach((e, key) => {
    clearTimeout(e.timer)
    if (!e.shown.size) entries.delete(key)
    else
      Object.assign(e, {
        data: undefined,
        error: undefined,
        fresh: false,
        timer: undefined,
        since: undefined,
      })
  })
}

function loadNow(key: string) {
  const e = entries.get(key)
  if (!e) return
  clearTimeout(e.timer)
  e.timer = e.since = undefined
  if (e.busy) return void (e.again = true)
  e.busy = e.fresh = true
  e.load()
    .then(
      (data) => Object.assign(e, { data, error: undefined }),
      (error: ApiError) => {
        if (error.status === 401) forgetAll()
        e.error = error
      },
    )
    .finally(() => {
      e.busy = false
      e.shown.forEach((show) => show())
      if (!e.again) return
      e.again = false
      later(key)
    })
}

function later(key: string) {
  const e = entries.get(key)
  if (!e) return
  if (!e.shown.size) return void (e.fresh = false)
  if (e.busy) return void (e.again = true)
  const now = clock()
  e.since ??= now
  clearTimeout(e.timer)
  e.timer = setTimeout(() => loadNow(key), Math.max(0, Math.min(QUIET, e.since + MOST - now)))
}

export function refresh(e?: LiveEvent) {
  if (!e?.kind) [...entries.keys()].forEach((k) => entries.get(k)!.shown.size && loadNow(k))
  else [...entries.keys()].filter((k) => k !== 'me').forEach(later)
  listeners.forEach((fn) => fn(e ?? {}))
}

export function useLive<T>(load: () => Promise<T>, key: string) {
  const [, redraw] = useState(0)
  const latest = useRef(load)
  useLayoutEffect(() => {
    latest.current = load
  })
  useEffect(() => {
    if (!entries.has(key))
      entries.set(key, {
        load: () => latest.current(),
        shown: new Set(),
        fresh: false,
        busy: false,
        again: false,
      })
    const e = entries.get(key)!
    e.load = () => latest.current()
    const show = () => redraw((n) => n + 1)
    e.shown.add(show)
    if (!e.fresh) loadNow(key)
    else show()
    return () => {
      e.shown.delete(show)
      if (!e.shown.size) e.fresh = false
    }
  }, [key])
  const e = entries.get(key)
  return { data: e?.data as T | undefined, error: e?.error }
}

export function useNow() {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    const off = onLive(() => (timer ??= setTimeout(() => ((timer = undefined), setNow(Date.now())), QUIET)))
    const minute = setInterval(() => setNow(Date.now()), 60_000)
    return () => (off(), clearTimeout(timer), clearInterval(minute))
  }, [])
  return now
}
