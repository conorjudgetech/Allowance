import { expect, type Page } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import type { Agent, Owner, Request, Resource } from '../src/api/types'

interface MockState {
  owner: Owner
  agents: Agent[]
  requests: Request[]
  resources: Resource[]
}

export async function passkey(page: Page) {
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('WebAuthn.enable')
  await cdp.send('WebAuthn.addVirtualAuthenticator', {
    options: {
      protocol: 'ctap2',
      transport: 'internal',
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  })
}

export const at = (page: Page, hhmm = '14:30') => page.clock.setFixedTime(new Date(`2026-12-13T${hhmm}:00Z`))

export async function signUp(page: Page) {
  await passkey(page)
  await at(page)
  await page.goto('/')
  await page.getByLabel('Your name').fill('Conor')
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByText('Running now')).toBeVisible()
}

export const tab = (page: Page, name: 'Home' | 'Resources' | 'Agents') =>
  page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name }).click()

export async function mock(page: Page, change: (state: MockState) => void) {
  await page.evaluate(`(() => {
    const state = JSON.parse(localStorage.getItem('allowance-cloud-mock'))
    ;(${change.toString()})(state)
    localStorage.setItem('allowance-cloud-mock', JSON.stringify(state))
  })()`)
  await page.reload()
}

export const call = (page: Page, method: string, path: string, body?: object) =>
  page.evaluate(
    async ({ method, path, body }) =>
      (
        await fetch(path, {
          method,
          headers: body ? { 'content-type': 'application/json' } : {},
          body: body ? JSON.stringify(body) : null,
        })
      ).json(),
    { method, path, body },
  )

export async function check(page: Page, name: string, settle = 400) {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.waitForTimeout(settle)
  const wider = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  expect(wider, `${name} is wider than the screen`).toBeLessThanOrEqual(0)
  const { violations } = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze()
  expect(
    violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`),
    name,
  ).toEqual([])
  await page.screenshot({ path: `screenshots/${name}.png` })
  await page.emulateMedia({ reducedMotion: 'no-preference' })
}
