<script setup lang="ts">
import { computed } from 'vue'
import { Languages } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAdventureSummaryTranslation } from '@/composables/useAdventureSummaryTranslation'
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
const { translation, loading, failed, toggleTranslation } = useAdventureSummaryTranslation(() => ({
  identity: normalizedSource.value,
  language: props.language,
  summary: props.summary || '',
}))
const showTranslation = computed(() => mismatch.value && Boolean(translation.value))
</script>

<template>
  <div v-if="mismatch || summary" class="space-y-2">
    <p v-if="mismatch" class="flex items-start gap-2 text-sm text-[var(--text-secondary)]">
      <Languages class="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      {{ summary ? t('adventureContentLanguage', { source: sourceName }) : t('adventureLanguageHint', { source: sourceName, language: targetName }) }}
    </p>
    <p v-if="summary" class="whitespace-pre-wrap text-sm leading-relaxed text-[var(--text-primary)]">
      {{ showTranslation ? translation : summary }}
    </p>
    <div v-if="mismatch && summary" class="flex flex-wrap items-center gap-2">
      <DfButton size="xs" variant="outline" :disabled="loading" @click="toggleTranslation">
        {{ loading ? t('adventureTranslating') : showTranslation ? t('adventureShowOriginal') : t('adventureTranslateSummary') }}
      </DfButton>
      <span v-if="showTranslation" class="text-[var(--text-muted)]">{{ t('adventureAiTranslation') }}</span>
      <span v-else-if="failed" role="status" class="text-[var(--danger)]">{{ t('adventureTranslationFailed') }}</span>
    </div>
  </div>
</template>
