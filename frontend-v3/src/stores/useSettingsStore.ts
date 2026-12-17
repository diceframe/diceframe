import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { AppConfig } from '@/api/types'

export const useSettingsStore = defineStore('settings', () => {
  const config = ref<AppConfig>({})
  const loading = ref(false)
  const loaded = ref(false)
  const error = ref('')

  const hasConfiguredProvider = computed(() => {
    const providers = config.value.ai_providers || []
    return Boolean(config.value.llm_provider_ref && config.value.model && providers.some(p => p.id === config.value.llm_provider_ref))
  })

  async function load() {
    loading.value = true
    error.value = ''
    try {
      const res = await configApi.get()
      const cfg = (res && typeof res === 'object' && 'config' in res && (res as { config?: AppConfig }).config)
        ? (res as { config: AppConfig }).config
        : res
      config.value = cfg || {}
      loaded.value = true
    } catch (err) {
      error.value = errorMessage(err)
    } finally {
      loading.value = false
    }
  }

  async function savePatch(patch: Record<string, unknown>) {
    const res = await configApi.save(patch)
    if (res?.config) {
      config.value = res.config
    } else {
      await load()
    }
    return res
  }

  return { config, loading, loaded, error, hasConfiguredProvider, load, savePatch }
})
