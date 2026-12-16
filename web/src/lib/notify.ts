export interface PushPayload {
  title?: string
  body?: string
  request_id?: string
  url?: string
}

interface Note {
  title: string
  body: string
  tag: string
  url: string
}

export function notificationFor(p: PushPayload): Note {
  return {
    title: p.title ?? 'Allowance',
    body: p.body ?? '',
    tag: p.request_id ?? 'allowance',
    url: p.url ?? (p.request_id ? `/requests/${p.request_id}` : '/'),
  }
}
