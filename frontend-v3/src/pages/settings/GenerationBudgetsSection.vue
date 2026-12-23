<script setup lang="ts">
import { Sliders } from 'lucide-vue-next'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'

type GenOptKey = 'temperature' | 'top_p' | 'frequency_penalty' | 'presence_penalty'
type NumericConfigKey =
  | 'context_recent_rounds'
  | 'model_request_timeout_seconds'
  | 'narrative_max_tokens'
  | 'character_gen_max_tokens'
  | 'summary_max_tokens'
  | 'brief_max_tokens'
  | 'analysis_max_tokens'
  | 'text_gen_max_tokens'

const { t } = useAppLocale()
const store = useSettingsStore()

function genOpt(key: GenOptKey): string {
  const val = store.config.llm_generation_options?.[key]
  return val === undefined || val === null ? '' : String(val)
}

function setGenOpt(key: GenOptKey, raw: string | number) {
  if (!store.config.llm_generation_options) store.config.llm_generation_options = {}
  const text = String(raw).trim()
  store.config.llm_generation_options[key] = text === '' ? null : Number(text)
}

function numOpt(key: NumericConfigKey): string | number {
  const val = store.config[key]
  return val === undefined || val === null ? '' : val
}

function setNumOpt(key: NumericConfigKey, raw: string | number) {
  if (typeof raw === 'number') {
    store.config[key] = Number.isFinite(raw) ? raw : undefined
    return
  }
  const text = raw.trim()
  const parsed = text === '' ? NaN : Number(text)
  store.config[key] = Number.isFinite(parsed) ? parsed : undefined
}
</script>

<template>
  <details class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] overflow-hidden">
    <summary class="px-4 py-3.5 text-sm font-semibold text-[var(--text-primary)] flex items-center gap-2 cursor-pointer select-none">
      <Sliders class="h-4 w-4 text-[var(--accent-strong)]" />
      <span>{{ t('generationTuningTitle') }}</span>
    </summary>
    <div class="p-4 pt-2 border-t border-[var(--border-subtle)] grid grid-cols-2 sm:grid-cols-4 gap-3">
      <DfField for-id="generation-temperature" :label="t('genTemperature')">
        <template #default="{ id }">
          <DfInput
            :id="id"
            type="number"
            step="0.05"
            :model-value="genOpt('temperature')"
            @update:model-value="setGenOpt('temperature', $event)"
          />
        </template>
      </DfField>
      <DfField for-id="generation-top-p" :label="t('genTopP')">
        <template #default="{ id }">
          <DfInput
            :id="id"
            type="number"
            step="0.05"
            :model-value="genOpt('top_p')"
            @update:model-value="setGenOpt('top_p', $event)"
          />
        </template>
      </DfField>
      <DfField for-id="generation-frequency-penalty" :label="t('genFreqPenalty')">
        <template #default="{ id }">
          <DfInput
            :id="id"
            type="number"
            step="0.1"
            :model-value="genOpt('frequency_penalty')"
            @update:model-value="setGenOpt('frequency_penalty', $event)"
          />
        </template>
      </DfField>
      <DfField for-id="generation-presence-penalty" :label="t('genPresPenalty')">
        <template #default="{ id }">
          <DfInput
            :id="id"
            type="number"
            step="0.1"
            :model-value="genOpt('presence_penalty')"
            @update:model-value="setGenOpt('presence_penalty', $event)"
          />
        </template>
      </DfField>
      <DfField for-id="generation-recent-rounds" :label="t('genRecentRounds')">
        <template #default="{ id }">
          <DfInput
            :id="id"
            type="number"
            :model-value="numOpt('context_recent_rounds')"
            @update:model-value="setNumOpt('context_recent_rounds', $event)"
          />
        </template>
      </DfField>
      <DfField for-id="generation-request-timeout" :label="t('genTimeoutSec')">
        <template #default="{ id }">
          <DfInput
            :id="id"
            type="number"
            :model-value="numOpt('model_request_timeout_seconds')"
            @update:model-value="setNumOpt('model_request_timeout_seconds', $event)"
          />
        </template>
      </DfField>
      <DfField for-id="generation-narrative-tokens" :label="t('narrativeTokens')">
        <template #default="{ id }">
          <DfInput
            :id="id"
            type="number"
            :model-value="numOpt('narrative_max_tokens')"
            @update:model-value="setNumOpt('narrative_max_tokens', $event)"
          />
        </template>
      </DfField>
      <DfField for-id="generation-character-tokens" :label="t('characterGenTokens')">
        <template #default="{ id }">
          <DfInput
            :id="id"
            type="number"
            :model-value="numOpt('character_gen_max_tokens')"
            @update:model-value="setNumOpt('character_gen_max_tokens', $event)"
          />
        </template>
      </DfField>
      <DfField for-id="generation-summary-tokens" :label="t('summaryTokens')">
        <template #default="{ id }">
          <DfInput
            :id="id"
            type="number"
            :model-value="numOpt('summary_max_tokens')"
            @update:model-value="setNumOpt('summary_max_tokens', $event)"
          />
        </template>
      </DfField>
      <DfField for-id="generation-brief-tokens" :label="t('briefTokens')">
        <template #default="{ id }">
          <DfInput
            :id="id"
            type="number"
            :model-value="numOpt('brief_max_tokens')"
            @update:model-value="setNumOpt('brief_max_tokens', $event)"
          />
        </template>
      </DfField>
      <DfField for-id="generation-analysis-tokens" :label="t('analysisTokens')">
        <template #default="{ id }">
          <DfInput
            :id="id"
            type="number"
            :model-value="numOpt('analysis_max_tokens')"
            @update:model-value="setNumOpt('analysis_max_tokens', $event)"
          />
        </template>
      </DfField>
      <DfField for-id="generation-text-tokens" :label="t('textGenTokens')">
        <template #default="{ id }">
          <DfInput
            :id="id"
            type="number"
            :model-value="numOpt('text_gen_max_tokens')"
            @update:model-value="setNumOpt('text_gen_max_tokens', $event)"
          />
        </template>
      </DfField>
    </div>
  </details>
</template>
