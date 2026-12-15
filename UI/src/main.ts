import { createApp } from 'vue'
import App from './App.vue'
import './glass.css'
import { desktop } from './native'

const root = document.getElementById('agentdisk-app')!
createApp(App, { desktop }).mount(root)
