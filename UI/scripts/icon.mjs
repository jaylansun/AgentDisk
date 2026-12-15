// Reuse the actual Vue artwork so the Dock and sidebar marks cannot drift apart.
import { chromium } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

const output = fileURLToPath(new URL('../../.build/AgentDisk.iconset/', import.meta.url))
await mkdir(output, { recursive: true })
const browser = await chromium.launch({ channel: 'chrome', headless: true })
try {
  const page = await browser.newPage({ viewport: { width: 1024, height: 1024 } })
  await page.goto(new URL('../dist/index.html', import.meta.url).href)
  const artwork = await page.locator('.brand .mark').evaluate(node => node.outerHTML)
  await page.setContent('<style>body {margin:0} svg{width:100%;height:100%}</style>' + artwork)
  for (const points of [16, 32, 128, 256, 512]) {
    for (const scale of [1, 2]) {
      const n = points * scale
      const filename = 'icon_' + points + 'x' + points + (scale === 2 ? '@2x' : '') + '.png'
      await page.setViewportSize({ width: n, height: n })
      await page.screenshot({ path: output + filename, omitBackground: true })
    }
  }
} finally {
  await browser.close()
}
