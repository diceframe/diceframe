<script setup lang="ts">
import { Sliders } from 'lucide-vue-next'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'

const { t } = useAppLocale()
const store = useSettingsStore()

function genOpt(key: 'temperature' | 'top_p' | 'frequency_penalty' | 'presence_penalty'): string {
  const val = store.config.llm_generation_options?.[key]
  return val === undefined || val === null ? '' : String(val)
}

function setGenOpt(key: 'temperature' | 'top_p' | 'frequency_penalty' | 'presence_penalty', raw: string) {
  if (!store.config.llm_generation_options) store.config.llm_generation_options = {}
  store.config.llm_generation_options[key] = raw.trim() === '' ? null : Number(raw)
}
</script>

<template>
  <details class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] overflow-hidden">
    <summary class="px-4 py-3.5 text-sm font-semibold text-[var(--text-primary)] flex items-center gap-2 cursor-pointer select-none">
      <Sliders class="h-4 w-4 text-[var(--accent-strong)]" />
      <span>{{ t('generationTuningTitle') }}</span>
    </summary>
    <div class="p-4 pt-2 border-t border-[var(--border-subtle)] grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
      <label class="space-y-1">
        <span class="text-[var(--text-muted)]">{{ t('genTemperature') }}</span>
        <input type="number" step="0.05" :value="genOpt('temperature')" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" @input="setGenOpt('temperature', ($event.target as HTMLInputElement).value)" />
      </label>
      <label class="space-y-1">
        <span class="text-[var(--text-muted)]">{{ t('genTopP') }}</span>
        <input type="number" step="0.05" :value="genOpt('top_p')" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" @input="setGenOpt('top_p', ($event.target as HTMLInputElement).value)" />
      </label>
      <label class="space-y-1">
        <span class="text-[var(--text-muted)]">{{ t('genFreqPenalty') }}</span>
        <input type="number" step="0.1" :value="genOpt('frequency_penalty')" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" @input="setGenOpt('frequency_penalty', ($event.target as HTMLInputElement).value)" />
      </label>
      <label class="space-y-1">
        <span class="text-[var(--text-muted)]">{{ t('genPresPenalty') }}</span>
        <input type="number" step="0.1" :value="genOpt('presence_penalty')" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" @input="setGenOpt('presence_penalty', ($event.target as HTMLInputElement).value)" />
      </label>
      <label class="space-y-1">
        <span class="text-[var(--text-muted)]">{{ t('genRecentRounds') }}</span>
        <input v-model.number="store.config.context_recent_rounds" type="number" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" />
      </label>
      <label class="space-y-1">
        <span class="text-[var(--text-muted)]">{{ t('genTimeoutSec') }}</span>
        <input v-model.number="store.config.model_request_timeout_seconds" type="number" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" />
      </label>
      <label class="space-y-1">
        <span class="text-[var(--text-muted)]">{{ t('narrativeTokens') }}</span>
        <input v-model.number="store.config.narrative_max_tokens" type="number" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" />
      </label>
      <label class="space-y-1">
        <span class="text-[var(--text-muted)]">{{ t('characterGenTokens') }}</span>
        <input v-model.number="store.config.character_gen_max_tokens" type="number" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" />
      </label>
      <label class="space-y-1">
        <span class="text-[var(--text-muted)]">{{ t('summaryTokens') }}</span>
        <input v-model.number="store.config.summary_max_tokens" type="number" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" />
      </label>
      <label class="space-y-1">
        <span class="text-[var(--text-muted)]">{{ t('briefTokens') }}</span>
        <input v-model.number="store.config.brief_max_tokens" type="number" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" />
      </label>
      <label class="space-y-1">
        <span class="text-[var(--text-muted)]">{{ t('analysisTokens') }}</span>
        <input v-model.number="store.config.analysis_max_tokens" type="number" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" />
      </label>
      <label class="space-y-1">
        <span class="text-[var(--text-muted)]">{{ t('textGenTokens') }}</span>
        <input v-model.number="store.config.text_gen_max_tokens" type="number" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[var(--text-primary)]" />
      </label>
    </div>
  </details>
</template>
