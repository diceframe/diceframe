<script setup lang="ts">
import { Languages } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAdventureSummaryTranslation } from '@/composables/useAdventureSummaryTranslation'
import { useAppLocale } from '@/lib/i18n'
import type { ModuleMarketItem } from './api'

const props = defineProps<{ item: ModuleMarketItem }>()
const { locale, t } = useAppLocale()
const { translation, loading, failed, toggleTranslation } = useAdventureSummaryTranslation(() => ({
  identity: [props.item.id, props.item.latest_version || props.item.version].join('@'),
  summary: (props.item.description || '').trim(),
  language: locale.value,
}))
</script>

<template>
  <section
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 px-4 py-3.5"
    :aria-label="t('marketCrossLanguageTitle')"
  >
    <h3 class="flex items-center gap-2 text-sm font-semibold text-[var(--accent-strong)]">
      <Languages class="h-4 w-4 shrink-0" aria-hidden="true" />
      {{ t('marketCrossLanguageTitle') }}
    </h3>
    <p class="mt-1 text-sm leading-relaxed text-[var(--text-secondary)]">
      {{ t('marketCrossLanguageHint') }}
    </p>

    <div v-if="(item.description || '').trim()" class="mt-3 space-y-2.5 border-t border-[var(--border-subtle)] pt-3">
      <p
        class="whitespace-pre-wrap break-words text-sm leading-relaxed text-[var(--text-primary)]"
        :lang="translation ? locale : item.languages?.length === 1 ? item.languages[0] : undefined"
        aria-live="polite"
      >
        {{ translation || item.description }}
      </p>
      <div class="flex flex-wrap items-center gap-x-3 gap-y-2">
        <DfButton size="sm" variant="outline" :loading="loading" @click="toggleTranslation">
          {{ loading ? t('adventureTranslating') : translation ? t('adventureShowOriginal') : t('marketTranslateSummary') }}
        </DfButton>
        <span v-if="translation" class="text-sm text-[var(--text-muted)]">{{ t('adventureAiTranslation') }}</span>
        <span v-else-if="failed" role="status" class="text-sm text-[var(--danger)]">{{ t('adventureTranslationFailed') }}</span>
      </div>
    </div>
  </section>
</template>
