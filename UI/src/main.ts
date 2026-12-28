import { createApp } from 'vue'
import App from './App.vue'
import '@thegw/liquidglass-vue/style.css'
import './glass.css'
import './discovery.css'
import './volume.css'
import './workspace.css'
import { desktop } from './native'

const root = document.getElementById('agentdisk-app')!
createApp(App, { desktop }).mount(root)
