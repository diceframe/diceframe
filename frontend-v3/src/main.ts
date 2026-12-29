import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { router } from './router'
import { i18n } from './lib/i18n'
import { initTheme } from './lib/theme'
import { installRuntimeRecovery, installViewportHeightSync } from './utils/runtimeRecovery'
import './features/rulesets/dnd2024/registerUi'
import './features/rulesets/coc7/registerUi'
import './styles/app.css'
import './styles/markdown.css'

installViewportHeightSync()
initTheme()

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(i18n)

installRuntimeRecovery(router)

void router.isReady().then(() => {
  app.mount('#app')
})
