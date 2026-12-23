<script setup lang="ts">
import { computed, watch } from 'vue'
import { Bot } from 'lucide-vue-next'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { AiProvider } from '@/api/types'
import {
  CREATE_AI_SEAT_SPEECH_MODES,
  CREATE_AI_SEAT_STYLES,
  chatModelsForProvider,
  type CreateAiSeatDraft,
} from '@/features/create/createAiSeat'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{ providers: AiProvider[] }>()
const draft = defineModel<CreateAiSeatDraft>({ default: () => ({}) })
const { t } = useAppLocale()

const chatProviders = computed(() => props.providers.filter(p => chatModelsForProvider(props.providers, p.id).length))
const models = computed(() => chatModelsForProvider(props.providers, String(draft.value.provider_ref || '')))
watch(models, (list) => {
  if (draft.value.provider_ref && !draft.value.model && list.length) update({ model: list[0] || '' })
}, { immediate: true })

function update(patch: Partial<CreateAiSeatDraft>) {
  draft.value = { ...draft.value, ...patch }
}

function onProviderChange(value: unknown) {
  const provider = String(value || '')
  const nextModels = provider ? chatModelsForProvider(props.providers, provider) : []
  update({ provider_ref: provider, model: provider ? (nextModels[0] || '') : '' })
}
</script>

<template>
  <div class="rounded-lg border border-[var(--accent-border)]/60 bg-[var(--accent-soft)]/20 p-3 space-y-2.5">
    <div class="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px] font-semibold text-[var(--accent-strong)]">
      <Bot class="h-3.5 w-3.5 shrink-0" />
      <span>{{ t('createAiSeatTitle') }}</span>
      <span class="font-normal text-[var(--text-muted)]">{{ t('createAiSeatInheritHint') }}</span>
    </div>
    <div v-if="!chatProviders.length" class="text-[11px] text-[var(--text-muted)]">{{ t('createAiSeatNoProviders') }}</div>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
      <label class="space-y-1 text-[11px] text-[var(--text-secondary)]">
        <span class="block">{{ t('aiSeat_provider') }}</span>
        <DfSelect :model-value="String(draft.provider_ref || '')" size="sm" :disabled="!chatProviders.length" @update:model-value="onProviderChange">
          <option value="">{{ t('aiSeat_inheritGame') }}</option>
          <option v-for="p in chatProviders" :key="p.id" :value="p.id">{{ p.name || p.id }}</option>
        </DfSelect>
      </label>
      <label class="space-y-1 text-[11px] text-[var(--text-secondary)]">
        <span class="block">{{ t('aiSeat_model') }}</span>
        <DfSelect :model-value="String(draft.model || '')" size="sm" :disabled="!draft.provider_ref || !models.length" @update:model-value="update({ model: String($event) })">
          <option v-if="!draft.provider_ref" value="">{{ t('aiSeat_inheritGame') }}</option>
          <option v-for="m in models" :key="m" :value="m">{{ m }}</option>
        </DfSelect>
      </label>
      <label class="space-y-1 text-[11px] text-[var(--text-secondary)]">
        <span class="block">{{ t('aiSeat_style') }}</span>
        <DfSelect :model-value="String(draft.style || '')" size="sm" @update:model-value="update({ style: String($event) as CreateAiSeatDraft['style'] })">
          <option value="">{{ t('aiSeat_inheritGame') }}</option>
          <option v-for="style in CREATE_AI_SEAT_STYLES" :key="style" :value="style">{{ t(`aiSeat_${style}`) }}</option>
        </DfSelect>
      </label>
      <label class="space-y-1 text-[11px] text-[var(--text-secondary)]">
        <span class="block">{{ t('aiSeat_speechMode') }}</span>
        <DfSelect :model-value="String(draft.speech_mode || '')" size="sm" @update:model-value="update({ speech_mode: String($event) as CreateAiSeatDraft['speech_mode'] })">
          <option value="">{{ t('aiSeat_inheritGame') }}</option>
          <option v-for="mode in CREATE_AI_SEAT_SPEECH_MODES" :key="mode" :value="mode">{{ t(`aiSeat_${mode}`) }}</option>
        </DfSelect>
      </label>
    </div>
    <label class="block space-y-1 text-[11px] text-[var(--text-secondary)]">
      <span class="block">{{ t('aiSeat_customNote') }}</span>
      <textarea
        :value="draft.custom_note || ''"
        rows="2"
        maxlength="200"
        :placeholder="t('aiSeat_customNotePlaceholder')"
        class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
        @input="update({ custom_note: ($event.target as HTMLTextAreaElement).value })"
      />
    </label>
  </div>
</template>
