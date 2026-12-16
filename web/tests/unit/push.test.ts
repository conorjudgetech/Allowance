import { afterEach, describe, expect, it, vi } from 'vitest'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.resetModules()
  localStorage.clear()
})

async function phone(subscription: object | null) {
  const sent: unknown[] = []
  vi.stubGlobal('Notification', { permission: 'granted' })
  vi.stubGlobal('PushManager', class {})
  Object.defineProperty(navigator, 'serviceWorker', {
    configurable: true,
    value: {
      ready: Promise.resolve({
        pushManager: { getSubscription: async () => subscription && { toJSON: () => subscription } },
      }),
    },
  })
  vi.doMock('../../src/api/client', () => ({ api: { subscribePush: async (s: unknown) => sent.push(s) } }))
  vi.stubEnv('MODE', 'production')
  const push = await import('../../src/api/push')
  return { push, sent }
}

describe('a phone that allowed notifications before', () => {
  it('sends its subscription again, so the account signed in now hears it', async () => {
    localStorage.setItem('allowance-push', 'https://push.example/old')
    const { push, sent } = await phone({
      endpoint: 'https://push.example/old',
      keys: { p256dh: 'p', auth: 'a' },
    })
    await push.resubscribe()
    expect(sent).toEqual([{ endpoint: 'https://push.example/old', keys: { p256dh: 'p', auth: 'a' } }])
  })

  it('with no subscription left, offers to ask again', async () => {
    localStorage.setItem('allowance-push', 'https://push.example/gone')
    const { push, sent } = await phone(null)
    await push.resubscribe()
    expect(sent).toEqual([])
    expect(push.canBuzz()).toBe('ask')
  })
})
