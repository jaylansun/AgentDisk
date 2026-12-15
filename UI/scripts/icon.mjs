// Only the application uses AppIcon. The sidebar, menu and WebView keep
// their existing mark and only need the smaller icon representations.
import { chromium } from '@playwright/test'
import { mkdir, readFile, rm } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

async function renderSet(page, name, sizes, styles) {
  const output = fileURLToPath(new URL('../.vite/' + name + '.iconset/', import.meta.url))
  const source = await readFile(new URL('../artwork/' + name + '.png', import.meta.url))
  // iconutil packs every size in the directory, including obsolete exports.
  await rm(output, { recursive: true, force: true })
  await mkdir(output, { recursive: true })
  await page.setContent(
    '<style>body { margin:0; display:grid; place-items:center; height:100vh }' +
    '.tile { position:relative; overflow:hidden; background:white; width:var(--side); aspect-ratio:1;' +
    'box-shadow:0 1.05vw 1.7vw -.2vw #00133638, 0 .2vw .6vw #00133612 }' +
    styles + '</style><div class="tile"><img src="data:image/png;base64,' + source.toString('base64') + '"></div>')
  await page.locator('img').evaluate(node => node.decode())
  for (const points of sizes) {
    const side = points * (points <= 32 ? 7 / 8 : 824 / 1024)
    for (const scale of [1, 2]) {
      const n = points * scale
      const filename = 'icon_' + points + 'x' + points + (scale === 2 ? '@2x' : '') + '.png'
      await page.setViewportSize({ width: n, height: n })
      await page.evaluate(({ px, points }) => {
        document.body.style.setProperty('--side', px + 'px')
        document.body.dataset.points = String(points)
      }, { px: Math.round(side * scale), points })
      await page.screenshot({ path: output + filename, omitBackground: true })
    }
  }
}

const browser = await chromium.launch({ channel: 'chrome', headless: true })
try {
  const page = await browser.newPage()
  // The existing in-app tile occupies x=78..1164, y=90..1176 in its master.
  await renderSet(page, 'AgentDisk', [16, 32, 128],
    '.tile { border-radius:26% } img { position:absolute; width:115.47%; left:-7.18%; top:-8.29% }')
  // Optically center the two glass sectors. Enlarge the symbol slightly at
  // Finder list sizes so the four-point cutout stays legible.
  await renderSet(page, 'AppIcon', [16, 32, 128, 256, 512],
    '.tile { border-radius:24% } img { display:block; width:100%; transform:translateX(.65%) scale(var(--zoom, 1)) }' +
    'body[data-points="16"] { --zoom:1.12 } body[data-points="32"] { --zoom:1.06 }')
} finally {
  await browser.close()
}
