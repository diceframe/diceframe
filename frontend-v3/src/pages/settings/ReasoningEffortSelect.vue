<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  disabled?: boolean
  size?: 'xs' | 'sm' | 'md'
  prefixLabel?: boolean
  ariaLabel?: string
  apiFormat?: string
}>(), {
  disabled: false,
  size: 'sm',
  prefixLabel: false,
  apiFormat: '',
})

const model = defineModel<string>({ default: '' })
const { t } = useAppLocale()

const PRESETS = ['', 'none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'] as const
const CUSTOM = '__custom__'
const CUSTOM_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/
const LABEL_KEYS: Record<string, string> = {
  '': 'reasoningEffortDefault',
  none: 'reasoningEffortNone',
  minimal: 'reasoningEffortMinimal',
  low: 'reasoningEffortLow',
  medium: 'reasoningEffortMedium',
  high: 'reasoningEffortHigh',
  xhigh: 'reasoningEffortXhigh',
  max: 'reasoningEffortMax',
}

const ANTHROPIC_UNSUPPORTED = new Set(['none', 'minimal'])

function isPreset(value: string): boolean {
  return (PRESETS as readonly string[]).includes(value)
}

function isPresetDisabled(option: string): boolean {
  return props.apiFormat.trim().toLowerCase() === 'anthropic' && ANTHROPIC_UNSUPPORTED.has(option)
}

const customMode = ref(Boolean(model.value) && !isPreset(model.value))
const customDraft = ref(customMode.value ? model.value : '')
let internalEmit = false
let ignoreEcho: string | null = null

function emitModel(value: string) {
  internalEmit = true
  ignoreEcho = value
  try {
    model.value = value
  } finally {
    internalEmit = false
  }
}

const customInvalid = computed(() => customMode.value && customDraft.value.trim().toLowerCase() === 'off')

const selectValue = computed({
  get: () => (customMode.value ? CUSTOM : (isPreset(model.value) ? model.value : '')),
  set: (next: string) => {
    if (next === CUSTOM) {
      customMode.value = true
      customDraft.value = isPreset(model.value) ? '' : model.value
      emitModel(customDraft.value)
      return
    }
    customMode.value = false
    customDraft.value = ''
    emitModel(next)
  },
})

watch(model, (next) => {
  if (internalEmit) return
  if (ignoreEcho !== null && next === ignoreEcho) {
    ignoreEcho = null
    return
  }
  if (customMode.value) {
    if (isPreset(next)) {
      if (next === '' && customDraft.value.trim().toLowerCase() === 'off') return
      customMode.value = false
      customDraft.value = ''
    }
    return
  }
  if (next && !isPreset(next)) {
    customMode.value = true
    customDraft.value = next
  }
}, { flush: 'sync' })

function presetLabel(value: string): string {
  const label = t(LABEL_KEYS[value] || 'reasoningEffortDefault')
  const full = value ? `${label} (${value})` : label
  return props.prefixLabel ? `${t('reasoningEffortLabel')}: ${full}` : full
}

const customLabel = computed(() => (
  props.prefixLabel ? `${t('reasoningEffortLabel')}: ${t('reasoningEffortCustom')}` : t('reasoningEffortCustom')
))

function onCustomInput(raw: string | number) {
  let next = String(raw ?? '').replace(/[^A-Za-z0-9._-]/g, '').slice(0, 64)
  next = next.replace(/^[^A-Za-z0-9]+/, '')
  customDraft.value = next
  if (next.toLowerCase() === 'off') {
    emitModel('')
    return
  }
  if (!next || CUSTOM_RE.test(next)) emitModel(next)
}
</script>

<template>
  <div class="space-y-1.5">
    <DfSelect
      :model-value="selectValue"
      :size="size"
      :disabled="disabled"
      :aria-label="ariaLabel || t('reasoningEffortLabel')"
      @update:model-value="selectValue = String($event ?? '')"
    >
      <option v-for="option in PRESETS" :key="option" :value="option" :disabled="isPresetDisabled(option)">{{ presetLabel(option) }}</option>
      <option :value="CUSTOM">{{ customLabel }}</option>
    </DfSelect>
    <template v-if="customMode">
      <DfInput
        :model-value="customDraft"
        :placeholder="t('reasoningEffortCustomPlaceholder')"
        :disabled="disabled"
        :aria-label="t('reasoningEffortCustom')"
        class="h-9 rounded-xl px-3 text-[13px]"
        :class="customInvalid ? 'border-[var(--danger)] focus:border-[var(--danger)]' : ''"
        @update:model-value="onCustomInput"
      />
      <p v-if="customInvalid" class="text-[11px] text-[var(--danger)]">{{ t('reasoningEffortCustomInvalid') }}</p>
    </template>
  </div>
</template>
