<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Languages } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { generationApi } from '@/api/modules/generation'
import { LOCALE_OPTIONS, normalizeLocale, useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  contentLocale?: string
  supportedLocales?: string[]
  language: string
  summary?: string
}>()
const { t } = useAppLocale()

function normLocale(raw?: string): string {
  return normalizeLocale(raw) || String(raw || '').trim().toLowerCase()
}

const normalizedTarget = computed(() => normLocale(props.language))
const normalizedSource = computed(() => normLocale(props.contentLocale))
const supportedByPack = computed(() =>
  Boolean(props.supportedLocales?.some(loc => normLocale(loc) === normalizedTarget.value)),
)
const mismatch = computed(() => {
  if (!normalizedSource.value || !normalizedTarget.value) return false
  if (normalizedSource.value === normalizedTarget.value) return false
  if (supportedByPack.value) return false
  return true
})
const targetName = computed(() => LOCALE_OPTIONS.find(option => option.value === normalizedTarget.value)?.label || props.language)
const sourceName = computed(() => LOCALE_OPTIONS.find(option => option.value === normalizedSource.value)?.label || props.contentLocale)
const requestKey = computed(() => JSON.stringify([normalizedSource.value, normalizedTarget.value, props.summary]))
const translated = ref<{ key: string; text: string } | null>(null)
const original = ref(false)
const loading = ref('')
const failed = ref('')

watch(
  requestKey,
  (key) => {
    const cached = summaryTranslationCache.get(key)
    translated.value = cached ? { key, text: cached } : null
    original.value = false
    failed.value = ''
  },
  { immediate: true },
)

const showTranslation = computed(() => mismatch.value && !original.value && translated.value?.key === requestKey.value)

async function toggleTranslation() {
  if (!props.summary || loading.value === requestKey.value) return
  if (translated.value?.key === requestKey.value) {
    original.value = !original.value
    return
  }
  const key = requestKey.value
  const cached = summaryTranslationCache.get(key)
  if (cached) {
    translated.value = { key, text: cached }
    original.value = false
    return
  }
  loading.value = key
  failed.value = ''
  try {
    const response = await generationApi.generateText(
      props.summary,
      t('adventureTranslateSummaryPrompt', { language: targetName.value }),
      props.language,
    )
    const text = (response.text || response.content || '').trim()
    if (response.ok === false || !text) throw new Error()
    summaryTranslationCache.set(key, text)
    if (key === requestKey.value) {
      translated.value = { key, text }
      original.value = false
    }
  } catch {
    if (key === requestKey.value) failed.value = key
  } finally {
    if (loading.value === key) loading.value = ''
  }
}
</script>

<script lang="ts">
const summaryTranslationCache = new Map<string, string>()
</script>

<template>
  <div v-if="mismatch || summary" class="space-y-2">
    <p v-if="mismatch" class="flex items-start gap-2 text-sm text-[var(--text-secondary)]">
      <Languages class="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      {{ summary ? t('adventureContentLanguage', { source: sourceName }) : t('adventureLanguageHint', { source: sourceName, language: targetName }) }}
    </p>
    <p v-if="summary" class="whitespace-pre-wrap text-sm leading-relaxed text-[var(--text-primary)]">
      {{ showTranslation ? translated?.text : summary }}
    </p>
    <div v-if="mismatch && summary" class="flex flex-wrap items-center gap-2">
      <DfButton size="xs" variant="outline" :disabled="loading === requestKey" @click="toggleTranslation">
        {{ loading === requestKey ? t('adventureTranslating') : showTranslation ? t('adventureShowOriginal') : t('adventureTranslateSummary') }}
      </DfButton>
      <span v-if="showTranslation" class="text-[var(--text-muted)]">{{ t('adventureAiTranslation') }}</span>
      <span v-else-if="failed === requestKey" role="status" class="text-[var(--danger)]">{{ t('adventureTranslationFailed') }}</span>
    </div>
  </div>
</template>
