import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { configApi } from '@/api/endpoints'
import { errorMessage, peekApiCache } from '@/api/client'
import type { AiProvider, AppConfig } from '@/api/types'
import { i18n } from '@/lib/i18n'

/**
 * Validate a provider base_url before saving or testing connection.
 * Mirrors backend `is_safe_external_url` scheme & host requirements while
 * permitting local providers (http://localhost / http://127.0.0.1 / LAN).
 */
export function isValidProviderBaseUrl(value: unknown): boolean {
  const raw = String(value || '').trim()
  if (!raw) return false
  try {
    const parsed = new URL(raw)
    return (parsed.protocol === 'http:' || parsed.protocol === 'https:') && Boolean(parsed.hostname)
  } catch {
    return false
  }
}

export function validateProviderBaseUrl(value: unknown): string {
  const raw = String(value || '').trim()
  if (!isValidProviderBaseUrl(raw)) {
    throw new Error(String(i18n.global.t('invalidBaseUrl')))
  }
  return raw
}

export function validateProvidersPatch(patch: Record<string, unknown>): void {
  if (!Array.isArray(patch.ai_providers)) return
  for (const entry of patch.ai_providers as Array<Partial<AiProvider> | null | undefined>) {
    if (!entry || typeof entry !== 'object') continue
    validateProviderBaseUrl(entry.base_url)
  }
}

function cloneConfig(cfg: AppConfig): AppConfig {
  try {
    return JSON.parse(JSON.stringify(cfg || {})) as AppConfig
  } catch {
    return { ...(cfg || {}) }
  }
}

export const useSettingsStore = defineStore('settings', () => {
  const cachedRaw = peekApiCache<AppConfig | { config?: AppConfig }>('/config')
  const cachedCfg = (cachedRaw && typeof cachedRaw === 'object' && 'config' in cachedRaw && cachedRaw.config
    ? cachedRaw.config
    : cachedRaw) as AppConfig | undefined
  const config = ref<AppConfig>(cachedCfg ? cloneConfig(cachedCfg) : {})
  const savedConfig = ref<AppConfig>(cachedCfg ? cloneConfig(cachedCfg) : {})
  const loading = ref(false)
  const loaded = ref(Boolean(cachedCfg))
  const error = ref('')
  let inFlight: Promise<void> | null = null

  const hasConfiguredProvider = computed(() => {
    const providerRef = String(config.value.llm_provider_ref || '').trim()
    const modelName = String(config.value.model || '').trim()
    if (!providerRef || !modelName) return false
    const provider = (config.value.ai_providers || []).find(p => p.id === providerRef)
    return Boolean(provider && isValidProviderBaseUrl(provider.base_url))
  })

  async function load() {
    if (inFlight) return inFlight
    loading.value = true
    error.value = ''
    inFlight = (async () => {
      try {
        const res = await configApi.get()
        const cfg = (res && typeof res === 'object' && 'config' in res && (res as { config?: AppConfig }).config)
          ? (res as { config: AppConfig }).config
          : res
        const next = cfg || {}
        config.value = next
        savedConfig.value = cloneConfig(next)
        loaded.value = true
      } catch (err) {
        error.value = errorMessage(err)
      } finally {
        loading.value = false
        inFlight = null
      }
    })()
    return inFlight
  }

  async function savePatch(patch: Record<string, unknown>) {
    validateProvidersPatch(patch)
    const res = await configApi.save(patch)
    if (res?.config) {
      config.value = res.config
      savedConfig.value = cloneConfig(res.config)
    } else {
      await load()
    }
    return res
  }

  function revertConfig() {
    config.value = cloneConfig(savedConfig.value)
  }

  async function testProvider(payload: {
    provider_id?: string
    base_url?: string
    api_format?: string
    api_key?: string
    model?: string
  }) {
    const resolvedBaseUrl = String(payload.base_url || '').trim()
      || String((config.value.ai_providers || []).find(p => p.id === payload.provider_id)?.base_url || '').trim()
    validateProviderBaseUrl(resolvedBaseUrl)
    return configApi.testProvider({
      ...payload,
      base_url: resolvedBaseUrl,
    })
  }

  return {
    config,
    savedConfig,
    loading,
    loaded,
    error,
    hasConfiguredProvider,
    load,
    savePatch,
    revertConfig,
    testProvider,
  }
})
