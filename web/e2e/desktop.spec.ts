import { expect, test, type Locator } from '@playwright/test'
import { check, signUp, tab } from './helpers'

const box = async (l: Locator) => (await l.boundingBox())!

test('on a laptop the tabs are a sidebar, Home has two columns, and a request opens in the middle', async ({
  page,
}) => {
  await signUp(page)
  const side = page.getByRole('navigation', { name: 'Main' })
  await expect(side.getByRole('link', { name: 'Home' })).toHaveAttribute('aria-current', 'page')
  await expect(side.getByRole('link', { name: 'Account' })).toContainText('Conor')
  await expect(page.getByRole('heading', { name: 'Home', level: 1 })).toBeVisible()
  const nav = await box(side)
  expect([nav.x, nav.y, nav.height]).toEqual([0, 0, 800])
  const running = await box(page.getByRole('link', { name: /Running now/ }))
  const today = await box(page.getByRole('heading', { name: 'Today' }))
  expect(running.x).toBeGreaterThanOrEqual(nav.width)
  expect(today.x).toBeGreaterThan(running.x + running.width)
  expect(today.y).toBeLessThan(running.y + running.height)
  await check(page, 'laptop-01-home')

  await page.getByRole('link', { name: /Claude Code asks for/ }).click()
  const sheet = page.getByRole('dialog', { name: 'Claude Code asks for a database' })
  await check(page, 'laptop-02-request')
  const offCentre = async () => {
    const { x, y, width, height } = await box(sheet)
    return Math.max(Math.abs(x + width / 2 - 640), Math.abs(y + height / 2 - 400))
  }
  await expect.poll(offCentre).toBeLessThan(2)
  await sheet.getByRole('button', { name: 'Close' }).click()

  await tab(page, 'Agents')
  await page.getByRole('link', { name: /Claude Code/ }).click()
  await expect(page.getByLabel('Monthly limit')).toHaveValue('€50')
  await expect(side.getByRole('link', { name: 'Agents' })).toHaveAttribute('aria-current', 'page')
  await check(page, 'laptop-03-agent')

  await side.getByRole('link', { name: 'Account' }).click()
  await expect(page.getByRole('heading', { name: 'Account' })).toBeVisible()
  await expect(side.getByRole('link', { name: 'Account' })).toHaveAttribute('aria-current', 'page')
  await check(page, 'laptop-04-account')
  await tab(page, 'Resources')
  await expect(page.getByRole('link', { name: /staging-web/ })).toBeVisible()
  await check(page, 'laptop-05-resources')
})

test('a narrow window on a laptop gets the phone layout', async ({ page }) => {
  await signUp(page)
  await page.setViewportSize({ width: 700, height: 800 })
  await expect(page.getByRole('heading', { name: 'Allowance' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Home', level: 1 })).toHaveCount(0)
  const buttons = await box(page.getByRole('navigation', { name: 'Main' }))
  expect(buttons.y).toBeGreaterThan(700)
  await check(page, 'laptop-06-narrow')
})
