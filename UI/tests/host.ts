import { test as base } from '@playwright/test'
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { readFile } from 'node:fs/promises'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'

export const test = base.extend<{ scenario: '' | 'workspace' | 'project-sync' | 'sessions' | 'session-pages' | 'discovery' | 'pictures' | 'running' | 'first-use' | 'many' | 'startup' | 'disk' | 'plain' | 'safe-partial' | 'partial' | 'uninstall-partial' }>({
  scenario: ['', { option: true }],
  page: async ({ page, scenario }, use) => {
    const file = new URL('../dist/index.html', import.meta.url)
    const html = (await readFile(file, 'utf8'))
      .replace('<div id="agentdisk-app"', '<div id="agentdisk-app" data-channel="test"')
      .replace('<head>', '<head><link rel="icon" href="data:,">')
    const venv = fileURLToPath(new URL('../../.venv/bin/python3', import.meta.url))
    const python = scenario === 'pictures' && existsSync(venv) ? venv : 'python3'
    const child = spawn(python, [fileURLToPath(new URL('../../Tests/browser_host.py', import.meta.url))],
      { stdio: ['pipe', 'pipe', 'inherit'], env: { ...process.env, AGENTDISK_TEST_SCENARIO: scenario } })
    const lines = createInterface({ input: child.stdout })
    const pending = new Map<number, (reply: unknown) => void>()
    lines.on('line', line => {
      const data = JSON.parse(line)
      pending.get(data.request)?.(data)
      pending.delete(data.request)
    })
    await page.exposeFunction('localTestHost', (message: string) => new Promise(resolve => {
      pending.set(JSON.parse(message).request, resolve)
      child.stdin.write(message + '\n')
    }))
    await page.addInitScript(mode => {
      const host = window as Window & { localTestHost: (msg: string) => Promise<unknown> }
      const operations: string[] = []
      Object.defineProperty(window, 'testOperations', { value: operations })
      const postMessage = async (message: string) => {
        operations.push(JSON.parse(message).op)
        if (mode === 'startup' && operations.at(-1) === 'scan' && !operations.includes('cleanSafe')) {
          // Hold the first scan until the user has already started the one-click action.
          Object.defineProperty(window, 'resumeScan', { value: async () => {
            const detail = operations.includes('cleanSafe') || operations.includes('cancel')
              ? { request: JSON.parse(message).request, result: false }
              : await host.localTestHost(message)
            window.dispatchEvent(new CustomEvent('agentdisk:data', { detail }))
          } })
          return
        }
        const detail = await host.localTestHost(message)
        window.dispatchEvent(new CustomEvent('agentdisk:data', { detail }))
      }
      Object.defineProperty(window, 'webkit', { value: { messageHandlers: { agentDiskData: { postMessage } } } })
    }, scenario)
    await page.route('**/*', route => route.request().url() === 'https://agentdisk.test/'
      ? route.fulfill({ contentType: 'text/html', body: html }) : route.abort())
    try {
      await page.goto('https://agentdisk.test/')
      await page.locator(scenario === 'startup' ? '.quick-clean:enabled' : '.plan-tabs').waitFor()
      await use(page)
    } finally {
      child.stdin.end()
      lines.close()
    }
  },
})
