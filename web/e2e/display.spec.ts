import { expect, test } from '@playwright/test'
import { call, check, signUp } from './helpers'

test('the desk display shows what is running, large, with what the agents asked for, and updates itself', async ({
  page,
}) => {
  await signUp(page)
  await page.goto('/spending?display=1')
  await expect(page.getByText('Sunday 13 December, 14:30')).toBeVisible()
  const running = page.getByRole('region', { name: 'Running now' })
  await expect(running).toContainText('€11.97')
  await expect(running).toContainText('of €100 a month')
  await expect(running).toContainText('12%')
  await expect(page.getByRole('region', { name: 'Agents' })).toContainText('Claude Code€11.97 of €50 a month')
  await expect(page.getByRole('region', { name: 'December' })).toContainText('€1.06 spent')
  const asked = page.getByRole('region', { name: 'Latest' })
  await expect(asked.getByRole('listitem')).toHaveCount(5)
  await expect(asked.getByRole('listitem').first()).toContainText('Database')
  await expect(asked.getByRole('listitem').first()).toContainText('Waiting')
  await expect(page.getByRole('navigation')).toHaveCount(0)
  await expect(page.getByRole('button')).toHaveCount(0)
  await expect(page.getByRole('link')).toHaveCount(0)
  const big = await running.locator('.figure').boundingBox()
  expect(big!.height).toBeGreaterThan(110)
  await check(page, 'ipad-01-display')

  const requests = (await call(page, 'GET', '/v1/requests')) as { id: string; status: string }[]
  await call(page, 'POST', `/v1/requests/${requests.find((r) => r.status === 'PENDING')!.id}/decline`)
  await expect(asked.getByRole('listitem').first()).toContainText('Declined')
  const resources = (await call(page, 'GET', '/v1/resources')) as { id: string; status: string }[]
  await call(page, 'POST', `/v1/resources/${resources.find((x) => x.status === 'RUNNING')!.id}/release`)
  await expect(running).toContainText('€0.00')
  await call(page, 'PUT', '/v1/owner/freeze', { frozen: true })
  await expect(page.getByText('All agents stopped')).toBeVisible()
})
