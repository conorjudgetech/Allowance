import { expect, test } from '@playwright/test'
import { at, call, check, mock, passkey, signUp, tab } from './helpers'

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

test('a waiting request shows its price, a smaller size, what it does to the limit, and the agent’s words', async ({
  page,
}) => {
  await signUp(page)
  await page.getByRole('link', { name: /Claude Code asks for/ }).click()
  const sheet = page.getByRole('dialog', { name: 'Claude Code asks for a database' })
  await expect(sheet.getByText('8 min left')).toBeVisible()
  const size = sheet.getByRole('group', { name: 'Size' })
  await expect(size.getByRole('button', { name: /^S0/ })).toHaveAttribute('aria-pressed', 'true')
  await expect(size.getByRole('button', { name: /^S0/ })).toContainText('Asked · 10 DTUs, 250 GB')
  await expect(size.getByRole('button', { name: /^Basic/ })).toContainText('Smaller · 5 DTUs, 2 GB')
  await expect(sheet.locator('.price')).toHaveText('€13.42 a month')
  await expect(sheet.getByText('Takes Claude Code to €25.39 of its €50')).toBeVisible()
  await expect(sheet.getByText('“for the staging copy of the app”')).toBeVisible()
  await expect(sheet.getByRole('button', { name: 'Approve' })).toBeVisible()
  await expect(sheet.getByRole('button', { name: 'Decline' })).toBeVisible()
  await check(page, 'phone-02-request')
  await size.getByRole('button', { name: /^Basic/ }).click()
  await expect(sheet.locator('.price')).toHaveText('€4.47 a month')
  await expect(sheet.getByText('Takes Claude Code to €16.44 of its €50')).toBeVisible()
  await check(page, 'phone-03-request-smaller')
})

test('approving the smaller size sends it, signed with the passkey, and creates exactly that', async ({
  page,
}) => {
  await signUp(page)
  await page.getByRole('link', { name: /Claude Code asks for/ }).click()
  const sheet = page.getByRole('dialog')
  await sheet.getByRole('button', { name: /^Basic/ }).click()
  const approval = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/approval'))
  await sheet.getByRole('button', { name: 'Approve' }).click()
  const body = (await approval).postDataJSON() as { size?: string; assertion?: { id?: string } }
  expect(body.size).toBe('Basic')
  expect(body.assertion?.id).toBeTruthy()
  await expect(sheet).toHaveCount(0)
  await expect(page.getByRole('link', { name: /asks for/ })).toHaveCount(0)
  await expect(page.getByRole('link', { name: /Running now/ })).toContainText('€16.44')
  const row = page.getByRole('listitem').filter({ hasText: '14:28' })
  await expect(row).toContainText('Small database')
  await expect(row).toContainText('€4.47')
  await row.getByRole('link').click()
  const after = page.getByRole('dialog', { name: 'Small database' })
  await expect(after.getByRole('list', { name: 'Why' }).getByRole('listitem')).toHaveText([
    'Requests over €10 a month need your approval.',
    'Approved as Small database (Basic) at €4.47 a month instead of S0.',
    'You approved it at 14:30.',
  ])
  await check(page, 'phone-04-approved')
  await after.getByRole('link', { name: /staging-db/ }).click()
  await expect(page.getByRole('heading', { name: 'staging-db' })).toBeVisible()
  await expect(page.getByText('€4.47 a month')).toBeVisible()
})

test('approving exactly what was asked sends no size', async ({ page }) => {
  await signUp(page)
  await page.getByRole('link', { name: /Claude Code asks for/ }).click()
  const approval = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/approval'))
  await page.getByRole('dialog').getByRole('button', { name: 'Approve' }).click()
  expect(((await approval).postDataJSON() as { size?: string }).size).toBeUndefined()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('link', { name: /Running now/ })).toContainText('€25.39')
  await expect(page.getByRole('listitem').filter({ hasText: '14:28' })).toContainText('€13.42')
})

test('declining creates nothing, and the amount is struck through', async ({ page }) => {
  await signUp(page)
  await page.getByRole('link', { name: /Claude Code asks for/ }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Decline' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  const row = page.getByRole('listitem').filter({ hasText: '14:28' })
  await expect(row).toContainText('Declined')
  await expect(row.locator('.struck')).toHaveText('€13.42')
  await expect(page.getByRole('link', { name: /Running now/ })).toContainText('€11.97')
  await row.getByRole('link').click()
  await expect(page.getByRole('dialog').getByRole('list', { name: 'Why' }).getByRole('listitem')).toHaveText([
    'Requests over €10 a month need your approval.',
    'You declined it at 14:30.',
  ])
})

test('a request opens by itself when an agent asks, and closes by itself once it is answered elsewhere', async ({
  page,
}) => {
  await signUp(page)
  const { id } = ((await call(page, 'GET', '/v1/requests')) as { id: string; status: string }[]).find(
    (r) => r.status === 'PENDING',
  )!
  const asks = { kind: 'request.created', request_id: id, payload: { status: 'PENDING', outcome: 'ASK' } }
  await page.evaluate((e) => (window as unknown as { mockEmit: (e: object) => void }).mockEmit(e), asks)
  const sheet = page.getByRole('dialog', { name: 'Claude Code asks for a database' })
  await expect(sheet).toBeVisible()
  await expect(page).toHaveURL(`/requests/${id}`)
  await call(page, 'POST', `/v1/requests/${id}/decline`)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page).toHaveURL('/')
  await expect(page.getByRole('listitem').filter({ hasText: '14:28' })).toContainText('Declined')
})

test('a request you opened yourself stays open when it is answered elsewhere, and says what happened', async ({
  page,
}) => {
  await signUp(page)
  await page.getByRole('link', { name: /Claude Code asks for/ }).click()
  const id = page.url().split('/').at(-1)!
  await call(page, 'POST', `/v1/requests/${id}/decline`)
  const sheet = page.getByRole('dialog', { name: 'Database' })
  await expect(sheet.getByText('Declined', { exact: true })).toBeVisible()
  await expect(sheet.getByRole('button', { name: 'Approve' })).toHaveCount(0)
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

test('a running resource can be kept for another period, then deleted', async ({ page }) => {
  await signUp(page)
  await tab(page, 'Resources')
  await expect(page.getByRole('heading', { name: 'Resources' })).toBeVisible()
  await expect(page.getByText('€11.97 a month')).toBeVisible()
  const server = page.getByRole('link', { name: /staging-web/ })
  await expect(server).toContainText('Deletes 20 Dec')
  await expect(server).toContainText('€11.97')
  await check(page, 'phone-06-resources')
  await server.click()
  await expect(page.getByRole('heading', { name: 'staging-web' })).toBeVisible()
  const facts = page.getByRole('list', { name: 'About staging-web' }).getByRole('listitem')
  await expect(facts).toHaveText(['Deletes20 Dec, 12:31', 'So far€0.03', 'Requested byClaude Code'])
  await check(page, 'phone-07-resource')
  await page.getByRole('button', { name: 'Keep until 20 Dec' }).click()
  await expect(facts.first()).toHaveText('Deletes20 Dec, 14:30')
  await page.getByRole('button', { name: 'Delete now' }).click()
  const sure = page.getByRole('dialog', { name: 'Delete staging-web?' })
  await expect(sure).toContainText('This deletes it in Azure and cannot be undone.')
  await check(page, 'phone-08-delete')
  await sure.getByRole('button', { name: 'Delete' }).click()
  await expect(page.getByText('Nothing is running.')).toBeVisible()
  await expect(page).toHaveURL('/resources')
})

test('an agent’s rules are rows: tightening saves at once, loosening needs the passkey', async ({ page }) => {
  await signUp(page)
  await tab(page, 'Agents')
  await expect(page.getByRole('link', { name: /Claude Code/ })).toContainText('€11.97 of €50 a month')
  await check(page, 'phone-09-agents')
  await page.getByRole('link', { name: /Claude Code/ }).click()
  await expect(page.getByRole('heading', { name: 'Claude Code' })).toBeVisible()
  await expect(page.getByLabel('Monthly limit')).toHaveValue('€50')
  await expect(page.getByLabel('Ask me above')).toHaveValue('€10')
  await expect(page.getByLabel('Refuse above')).toHaveValue('€20')
  await expect(page.getByLabel('Deletes after')).toHaveValue('7')
  const can = page.getByRole('group', { name: 'Can create' })
  await expect(can.getByRole('button', { name: 'Servers' })).toHaveAttribute('aria-pressed', 'true')
  await expect(can.getByRole('button', { name: 'GPU machines' })).toHaveAttribute('aria-pressed', 'false')
  await expect(page.getByRole('button', { name: 'Save' })).toHaveCount(0)
  await check(page, 'phone-10-agent')
  await page.getByLabel('Refuse above').fill('€60')
  await expect(page.getByText('“Refuse above” cannot be more than the monthly limit.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Save' })).toBeDisabled()
  await page.getByLabel('Refuse above').fill('twenty')
  await expect(page.getByText('Enter “Refuse above” as an amount, like €5 or €4.50.')).toBeVisible()
  await page.getByRole('button', { name: 'Cancel' }).click()
  await expect(page.getByLabel('Refuse above')).toHaveValue('€20')
  await page.getByLabel('Ask me above').fill('5')
  const tighter = page.waitForRequest((r) => r.method() === 'PUT' && r.url().endsWith('/rules'))
  await page.getByRole('button', { name: 'Save' }).click()
  expect((await tighter).postDataJSON()).toMatchObject({ ask_above_cents: 500 })
  expect(((await tighter).postDataJSON() as { assertion?: unknown }).assertion).toBeUndefined()
  await expect(page.getByRole('button', { name: 'Save' })).toHaveCount(0)
  await expect(page.getByLabel('Ask me above')).toHaveValue('€5')
  await can.getByRole('button', { name: 'GPU machines' }).click()
  const looser = page.waitForRequest((r) => r.method() === 'PUT' && r.url().endsWith('/rules'))
  await page.getByRole('button', { name: 'Save' }).click()
  expect(((await looser).postDataJSON() as { assertion?: { id?: string } }).assertion?.id).toBeTruthy()
  await expect(page.getByRole('button', { name: 'Save' })).toHaveCount(0)
  await page.reload()
  await expect(page.getByLabel('Ask me above')).toHaveValue('€5')
  await expect(can.getByRole('button', { name: 'GPU machines' })).toHaveAttribute('aria-pressed', 'true')
})

test('Spending shows the month so far, the forecast, each day, each agent and the credit', async ({
  page,
}) => {
  await signUp(page)
  await page.getByRole('link', { name: /Running now/ }).click()
  await expect(page.getByRole('heading', { name: 'December' })).toBeVisible()
  await expect(page.getByText('€1.06 spent')).toBeVisible()
  await expect(page.getByText('About €8.30 by 31 Dec')).toBeVisible()
  await expect(page.locator('.days .day')).toHaveCount(31)
  await expect(page.locator('.days .day i')).toHaveCount(9)
  await expect(page.getByRole('table', { name: 'Spent each day in December' }).getByRole('row')).toHaveCount(
    13,
  )
  const facts = page.getByRole('list', { name: 'This month' }).getByRole('listitem')
  await expect(facts).toHaveText(['Claude Code€1.06', 'Azure credit€130 a month'])
  await check(page, 'phone-11-spending')
  await page.getByRole('link', { name: 'Home' }).first().click()
  await expect(page.getByText('Running now')).toBeVisible()
})

test('adding an agent sets its rules, then shows the command once with the key hidden', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await signUp(page)
  await tab(page, 'Agents')
  await page.getByRole('link', { name: 'Add' }).click()
  await expect(page.getByRole('heading', { name: 'Add an agent' })).toBeVisible()
  await expect(page.getByLabel('Monthly limit')).toHaveValue('€50')
  await expect(page.getByLabel('Ask me above')).toHaveValue('€10')
  await expect(page.getByLabel('Refuse above')).toHaveValue('€20')
  await page.getByLabel('Name').fill('Codex')
  await check(page, 'phone-12-add-agent')
  const made = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/v1/agents'))
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByRole('heading', { name: 'Connect Codex' })).toBeVisible()
  expect((await made).postDataJSON()).toMatchObject({
    name: 'Codex',
    rules: { monthly_limit_cents: 5000, ask_above_cents: 1000, kinds: ['server', 'database'] },
  })
  const command = page.locator('code')
  await expect(command).toHaveText(
    'claude mcp add --transport http allowance https://api.allowance.pro/mcp --header "Authorization: Bearer alw_••••••••••••"',
  )
  await check(page, 'phone-13-connect')
  await page.getByRole('button', { name: 'Copy' }).click()
  await expect(page.getByRole('button', { name: 'Copied' })).toBeVisible()
  const copied = await page.evaluate(() => navigator.clipboard.readText())
  expect(copied).toMatch(
    /^claude mcp add --transport http allowance https:\/\/api\.allowance\.pro\/mcp --header "Authorization: Bearer alw_[0-9a-f]{32}"$/,
  )
  await page.getByRole('button', { name: 'Done' }).click()
  await expect(page.getByRole('heading', { name: 'Codex' })).toBeVisible()
  await expect(page.getByText('claude mcp add')).toHaveCount(0)
  await tab(page, 'Agents')
  await expect(page.getByRole('link', { name: /Codex/ })).toContainText('€0.00 of €50 a month')
})

test('a paused agent says why on Home and on its page, and resumes with the passkey', async ({ page }) => {
  await signUp(page)
  await mock(page, (state) => {
    state.agents[0]!.paused = true
    state.agents[0]!.paused_reason =
      "Claude Code asked for the same server 3 times in 2 minutes. It looks stuck, so it's paused."
  })
  const card = page.getByRole('link', { name: /Claude Code is paused/ })
  await expect(card).toContainText('Asked for the same server 3 times in 2 minutes.')
  await check(page, 'phone-14-paused')
  await card.click()
  await expect(page.getByRole('heading', { name: 'Claude Code' })).toBeVisible()
  await expect(page.getByText('Asked for the same server 3 times in 2 minutes.')).toBeVisible()
  await page.getByRole('button', { name: 'Resume' }).click()
  await expect(page.getByRole('button', { name: 'Resume' })).toHaveCount(0)
  await tab(page, 'Home')
  await expect(page.getByRole('link', { name: /is paused/ })).toHaveCount(0)
})

test('stopping all agents asks first, deletes what they made, and restarting needs the passkey', async ({
  page,
}) => {
  await signUp(page)
  await tab(page, 'Agents')
  await page.getByRole('button', { name: 'Stop all agents' }).click()
  const sure = page.getByRole('dialog', { name: 'Stop all agents?' })
  await expect(sure).toContainText('1 resource will be deleted.')
  await check(page, 'phone-15-stop')
  await sure.getByRole('button', { name: 'Stop all' }).click()
  const stopped = page.getByRole('region', { name: 'All agents stopped' })
  await expect(stopped).toContainText('Today, 14:30')
  await expect(stopped).toContainText('1 resource deleted')
  expect(
    (await call(page, 'GET', '/v1/resources')).filter((x: { status: string }) => x.status === 'RUNNING'),
  ).toEqual([])
  await tab(page, 'Home')
  await expect(page.getByRole('region', { name: 'All agents stopped' })).toBeVisible()
  await expect(page.getByRole('link', { name: /Running now/ })).toContainText('€0.00')
  await expect(page.getByRole('listitem').filter({ hasText: '14:28' })).toContainText('Cancelled')
  await check(page, 'phone-16-stopped')
  const restart = page.waitForRequest((r) => r.method() === 'PUT' && r.url().endsWith('/freeze'))
  await page.getByRole('button', { name: 'Restart' }).click()
  expect(((await restart).postDataJSON() as { assertion?: { id?: string } }).assertion?.id).toBeTruthy()
  await expect(page.getByRole('region', { name: 'All agents stopped' })).toHaveCount(0)
})

test('the account holds the limit for all agents, stop buttons and signing out', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await signUp(page)
  await page.getByRole('link', { name: 'Account' }).click()
  await expect(page.getByRole('heading', { name: 'Account' })).toBeVisible()
  await expect(page.getByLabel('Limit for all agents')).toHaveValue('€100')
  await check(page, 'phone-17-account')
  await page.getByLabel('Limit for all agents').fill('70')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('button', { name: 'Save' })).toHaveCount(0)
  await expect(page.getByLabel('Limit for all agents')).toHaveValue('€70')
  await page.getByLabel('New stop button').fill('Desk button')
  await page.getByRole('button', { name: 'Add' }).click()
  await expect(page.getByRole('heading', { name: 'Connect Desk button' })).toBeVisible()
  await expect(page.locator('code')).toHaveText('dev_••••••••••••')
  await page.getByRole('button', { name: 'Copy' }).click()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toMatch(/^dev_[0-9a-f]{32}$/)
  await page.getByRole('button', { name: 'Done' }).click()
  const button = page.getByRole('listitem').filter({ hasText: 'Desk button' })
  await expect(button).toContainText('Not pressed yet')
  await button.getByRole('button', { name: 'Remove Desk button' }).click()
  await expect(button).toHaveCount(0)
  await page.getByRole('link', { name: 'Done' }).click()
  await expect(page.getByRole('link', { name: /Running now/ })).toContainText('of €70 a month')
  await page.getByRole('link', { name: 'Account' }).click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('button', { name: 'Create account' })).toBeVisible()
})

test('with no agent yet, Home and Agents offer to add one', async ({ page }) => {
  await signUp(page)
  await tab(page, 'Agents')
  await page.getByRole('link', { name: /Claude Code/ }).click()
  await page.getByRole('button', { name: 'Remove agent' }).click()
  const sure = page.getByRole('dialog', { name: 'Remove Claude Code?' })
  await expect(sure).toContainText('Its key stops working. Its resources run until they are deleted.')
  await sure.getByRole('button', { name: 'Remove' }).click()
  await expect(page.getByText('No agents yet.')).toBeVisible()
  await check(page, 'phone-18-no-agents')
  await tab(page, 'Home')
  await page.getByRole('link', { name: 'Add an agent' }).click()
  await expect(page.getByRole('heading', { name: 'Add an agent' })).toBeVisible()
})
