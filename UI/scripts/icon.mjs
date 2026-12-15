// Package one white AgentDisk master at Dock, Finder and in-app resolutions.
// The original art is never embedded at full resolution in the WebView.
import { chromium } from '@playwright/test'
import { mkdir, readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

const output = fileURLToPath(new URL('../.vite/AgentDisk.iconset/', import.meta.url))
const source = await readFile(new URL('../artwork/AgentDisk.png', import.meta.url))
await mkdir(output, { recursive: true })
const browser = await chromium.launch({ channel: 'chrome', headless: true })
try {
  const page = await browser.newPage({ viewport: { width: 1024, height: 1024 } })
  // The painted tile occupies x=78..1164, y=90..1176 in the 1254 px canvas.
  // Clip the export to the tile and center it optically on a transparent canvas.
  await page.setContent(
    '<style>body { margin:0; display:grid; place-items:center; height:100vh }' +
    '.tile { position:relative; overflow:hidden; background:white; border-radius:26%;' +
    'width:var(--side); aspect-ratio:1; box-shadow:0 1.05vw 1.7vw -.2vw #00133638, 0 .2vw .6vw #00133612 }' +
    'img { position:absolute; width:115.47%; left:-7.18%; top:-8.29% }</style>' +
    '<div class="tile"><img src="data:image/png;base64,' + source.toString('base64') + '"></div>')
  await page.locator('img').evaluate(node => node.decode())
  for (const points of [16, 32, 128, 256, 512]) {
    // Give small representations a little more space for the eyes and slot.
    const side = points <= 32 ? points - (points === 16 ? 2 : 4) : points * 824 / 1024
    for (const scale of [1, 2]) {
      const n = points * scale
      const filename = 'icon_' + points + 'x' + points + (scale === 2 ? '@2x' : '') + '.png'
      await page.setViewportSize({ width: n, height: n })
      await page.evaluate(px => document.body.style.setProperty('--side', px + 'px'), Math.round(side * scale))
      await page.screenshot({ path: output + filename, omitBackground: true })
    }
  }
} finally {
  await browser.close()
}
