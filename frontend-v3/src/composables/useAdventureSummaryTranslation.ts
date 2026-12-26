import { computed, ref, watch } from 'vue'
import { generationApi } from '@/api/modules/generation'
import { LOCALE_OPTIONS, normalizeLocale, useAppLocale } from '@/lib/i18n'

const CACHE_LIMIT = 32
const translations = new Map<string, string>()
const requests = new Map<string, Promise<string>>()

export function clearAdventureSummaryTranslationCache(): void {
  translations.clear()
  requests.clear()
}

function loadTranslation(key: string, summary: string, language: string, prompt: string): Promise<string> {
  const cached = translations.get(key)
  if (cached) return Promise.resolve(cached)
  const pending = requests.get(key)
  if (pending) return pending
  const request = generationApi.generateText(summary, prompt, language)
    .then(response => {
      const text = (response.text || response.content || '').trim()
      if (response.ok === false || !text) throw new Error('Translation was empty')
      if (translations.size >= CACHE_LIMIT) {
        const oldest = translations.keys().next().value
        if (oldest !== undefined) translations.delete(oldest)
      }
      translations.set(key, text)
      return text
    })
    .finally(() => { requests.delete(key) })
  requests.set(key, request)
  return request
}

export function useAdventureSummaryTranslation(
  source: () => { identity: string; summary: string; language: string },
) {
  const { t } = useAppLocale()
  const requestKey = computed(() => {
    const { identity, summary, language } = source()
    const normalizedLang = normalizeLocale(language) || String(language || '').trim().toLowerCase()
    return JSON.stringify([identity, summary, normalizedLang])
  })
  const translated = ref<{ key: string; text: string } | null>(null)
  const showOriginal = ref(false)
  const loadingKeys = ref<Set<string>>(new Set())
  const errorKey = ref('')

  watch(
    requestKey,
    (key) => {
      const cached = translations.get(key)
      translated.value = cached ? { key, text: cached } : null
      showOriginal.value = false
      errorKey.value = ''
    },
    { immediate: true },
  )

  const translation = computed(() => (
    !showOriginal.value && translated.value?.key === requestKey.value ? translated.value.text : ''
  ))
  const loading = computed(() => loadingKeys.value.has(requestKey.value))
  const failed = computed(() => errorKey.value === requestKey.value)

  function setKeyLoading(key: string, active: boolean) {
    const next = new Set(loadingKeys.value)
    if (active) next.add(key)
    else next.delete(key)
    loadingKeys.value = next
  }

  async function toggleTranslation() {
    const { summary, language } = source()
    if (!summary.trim() || loading.value) return
    const key = requestKey.value
    if (translated.value?.key === key) {
      showOriginal.value = !showOriginal.value
      return
    }
    const cached = translations.get(key)
    if (cached) {
      translated.value = { key, text: cached }
      showOriginal.value = false
      return
    }
    const normalizedLang = normalizeLocale(language) || String(language || '').trim().toLowerCase()
    const target = LOCALE_OPTIONS.find(option => option.value === normalizedLang)?.label || language
    setKeyLoading(key, true)
    errorKey.value = ''
    try {
      const text = await loadTranslation(key, summary, language, t('adventureTranslateSummaryPrompt', { language: target }))
      if (requestKey.value === key) {
        translated.value = { key, text }
        showOriginal.value = false
      }
    } catch {
      if (requestKey.value === key) errorKey.value = key
    } finally {
      setKeyLoading(key, false)
    }
  }

  return { translation, loading, failed, toggleTranslation }
}
