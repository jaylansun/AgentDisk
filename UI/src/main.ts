import { createApp } from 'vue'
import App from './App.vue'
import './theme.css'
import './discovery.css'
import './volume.css'
import './workspace.css'
import { desktop } from './native'

const root = document.getElementById('agentdisk-app')!
createApp(App, { desktop }).mount(root)
