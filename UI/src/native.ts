import type { Page } from './model'

// This channel only carries presentation state. Never pass paths, text or records.
type WindowState = {
  page: Page
  count: number
  scanning: boolean
  quick: string
  modal: boolean
  theme: 'light' | 'dark' | 'auto'
  opaque: boolean
}
export type Material = 'liquid' | 'vibrancy' | 'solid'
export type MenuOptions = { showMenuBar: boolean, keepRunning: boolean }
type Host = Window & {
  webkit?: { messageHandlers?: { agentDiskChrome?: { postMessage: (state: WindowState | MenuOptions) => void } } }
}
const channel = (window as Host).webkit?.messageHandlers?.agentDiskChrome
export const desktop = !!channel && document.getElementById('agentdisk-app')?.hasAttribute('data-desktop') === true

export function reportState(state: WindowState | MenuOptions) {
  channel?.postMessage(state)
}

export function listenToMac(command: (key: string) => void, material: (name: Material) => void,
  menu: (options: MenuOptions) => void, quick: (ticket: string, grant: string) => void) {
  function receive(event: Event) {
    const { detail } = event as CustomEvent<unknown>
    if (detail === 'liquid' || detail === 'vibrancy' || detail === 'solid') material(detail)
    else if (typeof detail === 'string') command(detail)
    else if (detail && typeof detail === 'object' && 'quickGrant' in detail && typeof detail.quickGrant === 'string' &&
      'ticket' in detail && typeof detail.ticket === 'string') quick(detail.ticket, detail.quickGrant)
    else if (detail && typeof detail === 'object' &&
      'showMenuBar' in detail && typeof detail.showMenuBar === 'boolean' &&
      'keepRunning' in detail && typeof detail.keepRunning === 'boolean') {
      menu({ showMenuBar: detail.showMenuBar, keepRunning: detail.keepRunning })
    }
  }
  window.addEventListener('agentdisk:chrome', receive)
  return () => window.removeEventListener('agentdisk:chrome', receive)
}
