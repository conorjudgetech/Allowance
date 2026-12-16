import { chromium } from '@playwright/test'
import { readFile } from 'node:fs/promises'

const svg = await readFile('public/icons/icon.svg', 'utf8')
const browser = await chromium.launch()
const page = await browser.newPage()
for (const [name, size, inset] of [
  ['icon-192', 192, 0],
  ['icon-512', 512, 0],
  ['apple-touch-icon', 180, 0],
  ['icon-maskable-512', 512, 0.12],
]) {
  await page.setViewportSize({ width: size, height: size })
  await page.setContent(
    `<body style="margin:0;background:#2C68D4"><div style="padding:${size * inset}px">${svg.replace('<svg ', `<svg width="${size * (1 - 2 * inset)}" height="${size * (1 - 2 * inset)}" `)}</div></body>`,
  )
  await page.screenshot({ path: `public/icons/${name}.png` })
}
await browser.close()
