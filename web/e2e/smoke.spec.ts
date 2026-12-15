import { expect, test } from '@playwright/test'

test('@smoke the app loads and shows its name', async ({ page }) => {
  await page.goto('/')
  await expect(page).toHaveTitle('Allowance')
  await expect(page.getByText('Allowance', { exact: true }).first()).toBeVisible()
})

test('@smoke the API answers /version (with the expected commit, if given)', async ({ request }) => {
  const api = process.env.API_URL
  const commit = process.env.EXPECTED_COMMIT
  test.skip(!api, 'set API_URL to check the API')
  const res = await request.get(`${api}/version`)
  expect(res.status()).toBe(200)
  const version = await res.json()
  expect(version.commit).toMatch(/^[0-9a-f]{7,40}$/)
  if (commit) expect(version.commit).toContain(commit.slice(0, 7))
})
