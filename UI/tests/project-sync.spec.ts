import { expect, type Page } from '@playwright/test'
import { test } from './host'

test.use({ scenario: 'project-sync' })
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
const operations = (page: Page) => page.evaluate(() => (window as Window & { testOperations: string[] }).testOperations)
type Host = Window & { localTestHost: (message: string) => Promise<unknown>, releaseProjects?: () => void }

async function delayNextList(page: Page) {
  await page.evaluate(() => {
    const host = window as Host
    const send = host.localTestHost
    host.localTestHost = async message => {
      const result = await send(message)
      if (JSON.parse(message).op === 'projects') {
        host.localTestHost = send
        await new Promise<void>(resolve => { host.releaseProjects = resolve })
      }
      return result
    }
  })
}

const release = (page: Page) => page.evaluate(() => (window as Host).releaseProjects?.())

test('opening projects rechecks the goal inventory and later visits pick up renamed projects', async ({ page }) => {
  await button(page, '目标清理').click()
  await expect(page.locator('.goal-body')).toContainText('暂时不用的开发项目')
  await delayNextList(page)
  await button(page, '项目管理').click()
  const rows = page.locator('.project-entry')
  await expect(rows).toHaveCount(3)
  await expect(page.locator('.projects-view [role=status]')).toContainText('正在更新项目列表')
  const top = await rows.first().evaluate(el => el.getBoundingClientRect().top)
  await page.waitForFunction(() => 'releaseProjects' in window)
  await release(page)
  await expect(rows).toHaveCount(4)
  expect(await rows.first().evaluate(el => el.getBoundingClientRect().top)).toBe(top)
  await expect(rows.filter({ hasText: '新增服务' })).toHaveCount(1)
  await button(page, '会话中心').click()
  await button(page, '项目管理').click()
  await expect(rows.filter({ hasText: '改名后的服务' })).toHaveCount(1)
  await expect(rows.filter({ hasText: '新增服务' })).toHaveCount(0)
  await expect(rows).toHaveCount(4)
  const calls = await operations(page)
  expect(calls.filter(op => op === 'projects')).toHaveLength(3)
  expect(calls).not.toContain('scanDisk')
  expect(calls).not.toContain('chooseProject')
})

test('opening projects joins a pending lookup from the same scan', async ({ page }) => {
  await delayNextList(page)
  await button(page, '目标清理').click()
  await page.waitForFunction(() => 'releaseProjects' in window)
  await button(page, '项目管理').click()
  await expect(page.locator('.projects-view [role=status]')).toContainText('正在查找项目')
  await release(page)
  await expect(page.locator('.project-entry')).toHaveCount(3)
  expect((await operations(page)).filter(op => op === 'projects')).toHaveLength(1)
})

for (const scan of ['快速扫描', '扫描整个磁盘']) {
  test('a delayed list cannot overwrite results after ' + scan, async ({ page }) => {
    await delayNextList(page)
    await button(page, '项目管理').click()
    await page.waitForFunction(() => 'releaseProjects' in window)
    if (scan === '快速扫描') {
      await button(page, scan).click()
      await expect(button(page, '快速扫描')).toBeVisible()
    } else {
      await button(page, '首页').click()
      await button(page, scan).click()
      await expect(page.locator('.volume-stat')).toBeVisible()
      await button(page, '项目管理').click()
    }
    await release(page)
    const rows = page.locator('.project-entry')
    await expect(rows.filter({ hasText: '新增服务' })).toHaveCount(1)
    await expect(rows.filter({ hasText: '整盘项目' })).toHaveCount(scan === '快速扫描' ? 0 : 1)
    await expect(page.locator('.projects-view [role=status]')).toHaveCount(0)
    expect((await operations(page)).filter(op => op === 'projects')).toHaveLength(2)
  })
}
