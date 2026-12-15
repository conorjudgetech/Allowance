import { afterAll, afterEach, beforeAll, beforeEach, vi } from 'vitest'
import { setupServer } from 'msw/node'
import { handlers } from '../src/mock/handlers'
import { forget } from '../src/mock/db'

// See also: https://mswjs.io/docs/getting-started
export const server = setupServer(...handlers)
beforeAll(() => server.listen({ onUnhandledFrame: 'error' }))
beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-12-13T14:30:00Z'))
})
afterEach(() => {
  server.resetHandlers()
  forget()
  vi.useRealTimers()
})
afterAll(() => server.close())
