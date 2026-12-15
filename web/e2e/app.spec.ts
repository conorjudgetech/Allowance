import { expect, test } from '@playwright/test'
import { at, check, passkey } from './helpers'

test('signing in asks for a name and a passkey, and nothing else', async ({ page }) => {
  await passkey(page)
  await at(page)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Allowance' })).toBeVisible()
  await expect(page.getByText('Spending limits for AI agents.')).toBeVisible()
  await expect(page.getByLabel('Your name')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Create account' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible()
  await check(page, 'phone-00-sign-in')
})
