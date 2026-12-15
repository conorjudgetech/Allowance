import { network } from 'virtual:msw'
import { handlers } from './handlers'

export async function startMock() {
  network.configure({
    handlers: [...handlers],
    onUnhandledFrame: 'bypass',
    context: { quiet: true },
  })
  await network.enable()
}
