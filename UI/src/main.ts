import { createApp } from 'vue'
import App from './App.vue'
import './glass.css'

const root = document.getElementById('agentdisk-app')!
createApp(App, { desktop: root.hasAttribute('data-desktop') }).mount(root)
