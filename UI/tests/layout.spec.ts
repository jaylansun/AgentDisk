import { expect, type Locator, type Page } from '@playwright/test'
import { test } from './host'

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
const widths = [1060, 760, 375, 320]

test('home tabs keep the shared controls, source and scroll position in place', async ({ page }) => {
  const coordinates = () => page.evaluate(() => [
    '.overview', '.home-tools', '.volume-shortcut', '.plan-tabs', '.source-total', '[aria-label=清理来源]', '.analysis-line',
  ].map(selector => {
    const rect = document.querySelector(selector)?.getBoundingClientRect()
    return rect && [rect.x, rect.y, rect.width, rect.height].map(Math.round)
  }))
  const tab = (text: string) => page.locator('.plan-tabs').getByText(text, { exact: true }).click()
  const source = page.getByLabel('清理来源')
  for (const width of widths) {
    await page.setViewportSize({ width, height: 800 })
    await expect(page.locator('.home-tools')).toBeVisible()
    await expect(page.locator('.volume-shortcut')).toBeVisible()
    const initial = await coordinates()
    for (const name of ['空间去向', '风险分级', '清理建议']) {
      await tab(name)
      await expect(page.locator('.risk-list')).toBeVisible({ visible: name === '风险分级' })
      expect(await coordinates(), width + ' ' + name).toEqual(initial)
    }
  }
  await page.setViewportSize({ width: 1060, height: 560 })
  await page.locator('.change-title').click()
  await expect(page.locator('.growth-panel')).toBeVisible()
  const scroll = await page.evaluate(() => {
    window.scrollTo(0, 60)
    return window.scrollY
  })
  expect(scroll).toBeGreaterThan(0)
  await tab('风险分级')
  await expect(page.locator('.growth-panel')).toBeVisible()
  expect(await page.evaluate(() => window.scrollY)).toBe(scroll)
  await page.evaluate(() => window.scrollTo(0, 0))
  await source.selectOption('codex')
  const filtered = await coordinates()
  await tab('空间去向')
  await expect(source).toHaveValue('codex')
  expect(await coordinates()).toEqual(filtered)
})

test('navigation shares the window edges in expanded, icon and horizontal layouts', async ({ page }) => {
  async function check(mode: 'expanded' | 'icons' | 'horizontal') {
    const side = page.locator('.side')
    await expect(side).toBeVisible()
    const result = await side.evaluate(el => {
      const bounds = el.getBoundingClientRect()
      const layout = el.parentElement!.getBoundingClientRect()
      const style = getComputedStyle(el)
      const highlight = getComputedStyle(el.querySelector('nav')!, '::before')
      return {
        top: bounds.top - layout.top, left: bounds.left - layout.left,
        bottom: layout.bottom - bounds.bottom, right: layout.right - bounds.right,
        radius: style.borderRadius, shadow: style.boxShadow,
        round: highlight.width === highlight.height,
      }
    })
    expect(result).toMatchObject({ left: 0, top: 0, radius: '0px', shadow: 'none' })
    if (mode === 'horizontal') expect(result.right).toBe(0)
    else expect(result).toMatchObject({ bottom: 0, round: mode === 'icons' })
  }
  await check('expanded')
  await button(page, '收起侧栏').click()
  await check('icons')
  await button(page, '展开侧栏').click()
  await page.setViewportSize({ width: 640, height: 780 })
  await check('icons')
  await page.setViewportSize({ width: 375, height: 780 })
  await check('horizontal')
})

async function column(cells: Locator) {
  await expect(cells.nth(1)).toBeVisible()
  const boxes = await cells.evaluateAll(nodes => nodes.map(el => {
    const { left, right } = el.getBoundingClientRect()
    return { left, right, fits: el.scrollWidth <= el.clientWidth + 1 }
  }))
  const first = boxes[0]
  expect(first.right).toBeGreaterThan(first.left)
  for (const box of boxes) expect(box).toEqual({ ...first, fits: true })
}

async function files(page: Page, selector: string) {
  const list = page.locator(selector)
  await expect(list.nth(2)).toBeVisible()
  // Stress presentation only. Keep the synthetic index and cleanup tickets unchanged.
  await list.evaluateAll(rows => rows.forEach((row, index) => {
    row.querySelector('b')!.textContent = ['72.5 MiB', '60 MiB', '1023.9 GiB'][index % 3]
    row.querySelector('.file-columns > span:first-of-type small')!.textContent = '长文件夹/'.repeat(80)
  }))
  for (const width of widths) {
    await page.setViewportSize({ width, height: 780 })
    await column(list.locator('.risk-label'))
    await column(list.locator('b'))
    await column(list.locator('.finder'))
    expect(await list.evaluateAll(rows => rows.every(row => {
      const bounds = row.getBoundingClientRect()
      const name = row.querySelector('.file-columns > span:first-of-type')!.getBoundingClientRect()
      const badge = row.querySelector('.risk-label')?.getBoundingClientRect()
      const size = row.querySelector('b')!.getBoundingClientRect()
      const action = row.querySelector('.finder')!.getBoundingClientRect()
      return name.width >= 80 && name.right <= Math.min(badge?.left ?? size.left, size.left)
        && (!badge || badge.right <= size.left || badge.top >= size.bottom)
        && size.right <= action.left && action.right <= bounds.right + .5
    })), selector + ' at ' + width).toBe(true)
  }
}

test.describe('file columns', () => {
  test.use({ scenario: 'discovery' })
  test('risk, amount and Finder stay aligned across digits, long paths and narrow windows', async ({ page }) => {
    await page.locator('.plan-tabs').getByText('空间去向').click()
    await page.locator('[data-family=working]').click()
    await files(page, '.purpose-file')
    await button(page, '磁盘探索').click()
    await button(page, '大文件').click()
    await files(page, '.entry-list .entry')
  })
})

test.describe('disk directories', () => {
  test.use({ scenario: 'disk' })
  test('folders and regular files reserve space for optional actions', async ({ page }) => {
    await button(page, '整盘大文件').click()
    await button(page, '目录').click()
    await page.locator('.volume-main').filter({ hasText: '.codex' }).click()
    await expect(page.locator('.volume-crumbs')).toContainText('.codex')
    const rows = page.locator('.volume-file')
    await expect(rows.locator('.volume-check').first()).toBeVisible()
    await expect(rows.locator('.volume-main > svg:last-child').first()).toBeVisible()
    for (const width of widths) {
      await page.setViewportSize({ width, height: 780 })
      await column(rows.locator('.volume-number'))
      await column(rows.locator('.finder'))
      const edges = await rows.locator('.volume-name').evaluateAll(nodes =>
        nodes.map(node => node.getBoundingClientRect().left))
      expect(new Set(edges).size).toBe(1)
    }
  })
})
