
import { createApp } from 'vue'
import { createPinia } from 'pinia'

import App from './App.vue'
import router from './router'
import './styles/globals.css'

// A desktop shell renders the page edge to edge; the traffic lights need room
// above the sidebar, and the sidebar head doubles as the window drag handle.
const shellBridge = (window as any).__AF_SHELL__
if (shellBridge?.titleBarInset) {
  document.documentElement.classList.add('af-shell')
  document.documentElement.style.setProperty('--titlebar-inset', `${shellBridge.titleBarInset}px`)
}

const app = createApp(App)

app.config.errorHandler = (error, _instance, info) => {
  console.error('[alphaforge]', info, error)
  const host = document.getElementById('app')
  if (!host || document.getElementById('app-error-banner')) return
  const banner = document.createElement('div')
  banner.id = 'app-error-banner'
  banner.className = 'app-error-banner'
  banner.textContent = 'Something went wrong. Reload the page to continue.'
  host.prepend(banner)
}

app.use(createPinia())
app.use(router)
app.mount('#app')
