import { network } from 'virtual:msw'
import { emit } from './db'
import { handlers, liveHandler } from './handlers'

export async function startMock() {
  network.configure({
    handlers: [...handlers, liveHandler()],
    onUnhandledFrame: 'bypass',
    context: { quiet: true },
  })
  await network.enable()
  Object.assign(window, { mockEmit: emit })
}
