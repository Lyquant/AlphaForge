
import { createApp } from 'vue'
import { createPinia } from 'pinia'

import App from './App.vue'
import router from './router'
import './styles/globals.css'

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
