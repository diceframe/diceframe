<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { useAppLocale } from '@/lib/i18n'

export interface GmStyleValue {
  tone: string
  verbosity: 'brief' | 'normal' | 'detailed'
  pace: 'slow' | 'normal' | 'fast'
  custom_instructions: string
}

const PRESET_TONES = new Set(['', 'literary', 'direct', 'humorous', 'dark'])
const MAX_CUSTOM_CHARS = 2000

const props = withDefaults(defineProps<{
  allowInherit?: boolean
  inheritLabel?: string
  customLabel?: string
  idPrefix?: string
}>(), {
  allowInherit: false,
  inheritLabel: '',
  customLabel: '',
  idPrefix: 'gm-style',
})

const model = defineModel<GmStyleValue | null>({ default: null })
const { t } = useAppLocale()

function normalizeStyle(raw: GmStyleValue | null | undefined): GmStyleValue {
  const tone = String(raw?.tone || '')
  const verbosity = raw?.verbosity === 'brief' || raw?.verbosity === 'detailed' ? raw.verbosity : 'normal'
  const pace = raw?.pace === 'slow' || raw?.pace === 'fast' ? raw.pace : 'normal'
  const custom_instructions = String(raw?.custom_instructions || '').slice(0, MAX_CUSTOM_CHARS)
  return { tone, verbosity, pace, custom_instructions }
}

const isInherited = computed(() => props.allowInherit && model.value === null)
const style = computed<GmStyleValue>(() => normalizeStyle(model.value))

const customToneInput = ref('')
const customToneSelected = ref(false)
const toneMode = computed(() => (
  customToneSelected.value || !PRESET_TONES.has(style.value.tone)
    ? '__custom__'
    : style.value.tone
))

watch(
  () => style.value.tone,
  (next) => {
    if (!PRESET_TONES.has(next)) {
      customToneInput.value = next
      customToneSelected.value = true
    }
  },
  { immediate: true },
)

function updateField<K extends keyof GmStyleValue>(key: K, val: GmStyleValue[K]) {
  model.value = { ...style.value, [key]: val }
}

function setInheritMode(mode: string) {
  if (mode === 'inherit') {
    model.value = null
  } else {
    model.value = normalizeStyle(model.value)
  }
}

function onToneSelect(val: string) {
  if (val === '__custom__') {
    customToneSelected.value = true
    updateField('tone', customToneInput.value.trim() || '')
  } else {
    customToneSelected.value = false
    customToneInput.value = ''
    updateField('tone', val)
  }
}

function onCustomToneChange(val: string) {
  customToneInput.value = val.slice(0, 120)
  updateField('tone', customToneInput.value)
}
</script>

<template>
  <div class="space-y-3 text-xs">
    <DfField v-if="allowInherit" :for-id="`${idPrefix}-mode`" :label="t('gmStyleModeLabel')" class="space-y-1">
      <template #default="{ id }">
        <DfSelect
          :id="id"
          size="sm"
          :model-value="isInherited ? 'inherit' : 'custom'"
          @update:model-value="setInheritMode(String($event))"
        >
          <option value="inherit">{{ inheritLabel || t('gmStyleFollowWorld') }}</option>
          <option value="custom">{{ customLabel || t('gmStyleCustomOverride') }}</option>
        </DfSelect>
      </template>
    </DfField>

    <template v-if="!isInherited">
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
        <DfField :for-id="`${idPrefix}-tone`" :label="t('gmStyleTone')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              size="sm"
              :model-value="toneMode"
              @update:model-value="onToneSelect(String($event))"
            >
              <option value="">{{ t('gmStyleToneDefault') }}</option>
              <option value="literary">{{ t('gmStyleToneLiterary') }}</option>
              <option value="direct">{{ t('gmStyleToneDirect') }}</option>
              <option value="humorous">{{ t('gmStyleToneHumorous') }}</option>
              <option value="dark">{{ t('gmStyleToneDark') }}</option>
              <option value="__custom__">{{ t('gmStyleToneCustom') }}</option>
            </DfSelect>
          </template>
        </DfField>

        <DfField :for-id="`${idPrefix}-verbosity`" :label="t('gmStyleVerbosity')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              size="sm"
              :model-value="style.verbosity"
              @update:model-value="updateField('verbosity', $event as GmStyleValue['verbosity'])"
            >
              <option value="brief">{{ t('gmStyleBrief') }}</option>
              <option value="normal">{{ t('gmStyleNormal') }}</option>
              <option value="detailed">{{ t('gmStyleDetailed') }}</option>
            </DfSelect>
          </template>
        </DfField>

        <DfField :for-id="`${idPrefix}-pace`" :label="t('gmStylePace')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              size="sm"
              :model-value="style.pace"
              @update:model-value="updateField('pace', $event as GmStyleValue['pace'])"
            >
              <option value="slow">{{ t('gmStylePaceSlow') }}</option>
              <option value="normal">{{ t('gmStyleNormal') }}</option>
              <option value="fast">{{ t('gmStylePaceFast') }}</option>
            </DfSelect>
          </template>
        </DfField>
      </div>

      <DfField v-if="toneMode === '__custom__'" :for-id="`${idPrefix}-tone-custom`" :label="t('gmStyleToneCustom')" class="space-y-1">
        <template #default="{ id }">
          <DfInput
            :id="id"
            :model-value="customToneInput"
            :placeholder="t('gmStyleToneCustomPlaceholder')"
            @update:model-value="onCustomToneChange(String($event ?? ''))"
          />
        </template>
      </DfField>

      <DfField :for-id="`${idPrefix}-instructions`" class="space-y-1">
        <template #default="{ id }">
          <div class="flex items-center justify-between gap-2">
            <label :for="id" class="text-[11.5px] font-medium text-[var(--text-secondary)]">{{ t('gmStyleInstructionsLabel') }}</label>
            <span class="font-mono text-[10.5px] text-[var(--text-muted)] tabular-nums">
              {{ style.custom_instructions.length }} / {{ MAX_CUSTOM_CHARS }}
            </span>
          </div>
          <DfTextarea
            :id="id"
            :rows="3"
            :model-value="style.custom_instructions"
            :placeholder="t('gmStyleInstructionsPlaceholder')"
            @update:model-value="updateField('custom_instructions', String($event ?? '').slice(0, MAX_CUSTOM_CHARS))"
          />
        </template>
      </DfField>
    </template>
  </div>
</template>
