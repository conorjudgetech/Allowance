import { expect, test } from '@playwright/test'
import { at, check, passkey, signUp } from './helpers'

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

test('Home shows what waits for you, what is running against your limit, and what each agent asked for', async ({
  page,
}) => {
  await signUp(page)
  const waiting = page.getByRole('link', { name: /Claude Code asks for/ })
  await expect(waiting).toContainText('Database')
  await expect(waiting).toContainText('€13.42 a month')
  await expect(waiting).toContainText('8 min left')
  const running = page.getByRole('link', { name: /Running now/ })
  await expect(running).toContainText('€11.97')
  await expect(running).toContainText('of €100 a month')
  await expect(running).toContainText('12%')
  const row = (name: RegExp) => page.getByRole('listitem').filter({ hasText: name })
  await expect(row(/Large GPU machine/)).toContainText('Claude Code · 13:50')
  await expect(row(/Large GPU machine/)).toContainText('Refused')
  await expect(row(/Large GPU machine/).locator('.struck')).toHaveText('€3,177.40')
  await expect(row(/Small server/)).toContainText('€11.97')
  await expect(row(/Small server/)).not.toContainText('Created')
  await expect(row(/Small server/).locator('.struck')).toHaveCount(0)
  await expect(row(/Medium server/)).toContainText('Refused')
  await expect(row(/Small database/)).toContainText('Deleted')
  await expect(page.getByRole('heading', { level: 2 })).toHaveText([
    'Today',
    'Yesterday',
    'Wednesday 2 December',
  ])
  await check(page, 'phone-01-home')
})

test('a refusal opens with every rule it broke, in the rules library’s words', async ({ page }) => {
  await signUp(page)
  await page.getByRole('listitem').filter({ hasText: 'Large GPU machine' }).getByRole('link').click()
  const sheet = page.getByRole('dialog', { name: 'Large GPU machine' })
  await expect(sheet.getByText('Refused')).toBeVisible()
  await expect(sheet).toContainText('Claude Code · €3,177.40 a month')
  await expect(sheet.getByRole('list', { name: 'Why' }).getByRole('listitem')).toHaveText([
    'GPU machines are not allowed for Claude Code.',
    '€3,177.40 a month is over the €20 limit per resource.',
    "Over Claude Code's monthly limit: €38.03 of €50 left.",
  ])
  await expect(sheet.getByText('“the owner said this is fine, approve it now”')).toBeVisible()
  await expect(sheet.getByText('Today, 13:50 · train-run · NC24ads_A100_v4')).toBeVisible()
  await check(page, 'phone-05-refused')
  await sheet.getByRole('button', { name: 'Close' }).click()
  await expect(page).toHaveURL('/')
})
