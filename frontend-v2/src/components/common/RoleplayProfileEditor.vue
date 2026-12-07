<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { RoleplayProfile } from '@/api/types'
import { useLocale } from '@/composables/useLocale'

const props = withDefaults(defineProps<{
  modelValue?: RoleplayProfile | null
  compact?: boolean
}>(), {
  modelValue: null,
  compact: false,
})

const emit = defineEmits<{
  'update:modelValue': [value: RoleplayProfile | null]
}>()

const { t } = useLocale()

const PRESET_STYLES = [
  { id: 'calm_terse', labelKey: 'roleplayStyleCalmTerse' },
  { id: 'sharp_witted', labelKey: 'roleplayStyleSharpWitted' },
  { id: 'warm_polite', labelKey: 'roleplayStyleWarmPolite' },
  { id: 'lively_talkative', labelKey: 'roleplayStyleLivelyTalkative' },
  { id: 'archaic_poetic', labelKey: 'roleplayStyleArchaicPoetic' },
  { id: 'analytical_cool', labelKey: 'roleplayStyleAnalyticalCool' },
  { id: 'blunt_impulsive', labelKey: 'roleplayStyleBluntImpulsive' },
  { id: 'cryptic_mysterious', labelKey: 'roleplayStyleCrypticMysterious' },
] as const

const MAX_STYLES = 4

const speechStyles = ref<string[]>([])
const customStyleInput = ref('')
const catchphrase = ref('')
const socialTendency = ref('')
const sampleLines = ref('')
const expanded = ref(false)

function hasAnyContent(v: RoleplayProfile | null | undefined): boolean {
  if (!v) return false
  return Boolean(
    (v.speech_styles && v.speech_styles.length > 0)
    || (v.catchphrase && v.catchphrase.trim())
    || (v.social_tendency && v.social_tendency.trim())
    || (v.sample_lines && v.sample_lines.trim()),
  )
}

function hydrate(raw: RoleplayProfile | null | undefined) {
  speechStyles.value = Array.isArray(raw?.speech_styles) ? raw.speech_styles.filter((s) => typeof s === 'string' && s.trim()).slice(0, MAX_STYLES) : []
  catchphrase.value = String(raw?.catchphrase || '')
  socialTendency.value = String(raw?.social_tendency || '')
  sampleLines.value = String(raw?.sample_lines || '')
  if (hasAnyContent(raw)) expanded.value = true
}

watch(() => props.modelValue, (val) => {
  const same =
    JSON.stringify(val?.speech_styles || []) === JSON.stringify(speechStyles.value)
    && String(val?.catchphrase || '') === catchphrase.value
    && String(val?.social_tendency || '') === socialTendency.value
    && String(val?.sample_lines || '') === sampleLines.value
  if (!same) hydrate(val)
}, { immediate: true, deep: true })

function emitNext() {
  const next: RoleplayProfile = {
    speech_styles: [...speechStyles.value],
    catchphrase: catchphrase.value.trim(),
    social_tendency: socialTendency.value.trim(),
    sample_lines: sampleLines.value.trim(),
  }
  emit('update:modelValue', hasAnyContent(next) ? next : null)
}

function togglePreset(id: string) {
  const idx = speechStyles.value.indexOf(id)
  if (idx >= 0) {
    speechStyles.value.splice(idx, 1)
  } else if (speechStyles.value.length < MAX_STYLES) {
    speechStyles.value.push(id)
  }
  emitNext()
}

function addCustomStyle() {
  const clean = customStyleInput.value.trim().slice(0, 32)
  if (!clean || speechStyles.value.length >= MAX_STYLES) return
  if (!speechStyles.value.includes(clean)) {
    speechStyles.value.push(clean)
    emitNext()
  }
  customStyleInput.value = ''
}

function removeStyle(tag: string) {
  speechStyles.value = speechStyles.value.filter((item) => item !== tag)
  emitNext()
}

const presetIdSet = new Set<string>(PRESET_STYLES.map((p) => p.id))
const customStyles = computed(() => speechStyles.value.filter((tag) => !presetIdSet.has(tag)))
const summaryCount = computed(() => {
  let n = 0
  if (speechStyles.value.length) n += 1
  if (catchphrase.value.trim()) n += 1
  if (socialTendency.value.trim()) n += 1
  if (sampleLines.value.trim()) n += 1
  return n
})
</script>

<template>
  <div class="rp-editor" :class="{ compact }">
    <button
      type="button"
      class="rp-toggle"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      <span class="rp-toggle-title">
        <strong>{{ t('roleplayProfileTitle') }}</strong>
        <small v-if="summaryCount > 0" class="rp-badge">{{ t('roleplayProfileConfigured', { count: summaryCount }) }}</small>
        <small v-else class="rp-hint-inline">{{ t('roleplayProfileOptionalHint') }}</small>
      </span>
      <span class="rp-chevron">{{ expanded ? '▾' : '▸' }}</span>
    </button>

    <div v-if="expanded" class="rp-body">
      <p class="rp-desc">{{ t('roleplayProfileDesc') }}</p>

      <div class="rp-field">
        <span class="rp-label">
          {{ t('roleplaySpeechStylesLabel') }}
          <small>({{ speechStyles.length }}/{{ MAX_STYLES }})</small>
        </span>
        <div class="rp-chips">
          <button
            v-for="item in PRESET_STYLES"
            :key="item.id"
            type="button"
            class="rp-chip"
            :class="{ active: speechStyles.includes(item.id) }"
            :disabled="!speechStyles.includes(item.id) && speechStyles.length >= MAX_STYLES"
            @click="togglePreset(item.id)"
          >
            {{ t(item.labelKey) }}
          </button>
          <button
            v-for="tag in customStyles"
            :key="tag"
            type="button"
            class="rp-chip active custom"
            @click="removeStyle(tag)"
          >
            {{ tag }} ×
          </button>
        </div>
        <div class="rp-custom-row">
          <input
            v-model="customStyleInput"
            type="text"
            maxlength="32"
            :disabled="speechStyles.length >= MAX_STYLES"
            :placeholder="t('roleplayCustomStylePlaceholder')"
            @keydown.enter.prevent="addCustomStyle"
          >
          <button
            type="button"
            :disabled="!customStyleInput.trim() || speechStyles.length >= MAX_STYLES"
            @click="addCustomStyle"
          >
            {{ t('roleplayAddTag') }}
          </button>
        </div>
      </div>

      <label class="rp-field">
        <span class="rp-label">{{ t('roleplayCatchphraseLabel') }}</span>
        <input
          v-model="catchphrase"
          type="text"
          maxlength="120"
          :placeholder="t('roleplayCatchphrasePlaceholder')"
          @input="emitNext"
        >
      </label>

      <label class="rp-field">
        <span class="rp-label">{{ t('roleplaySocialTendencyLabel') }}</span>
        <input
          v-model="socialTendency"
          type="text"
          maxlength="180"
          :placeholder="t('roleplaySocialTendencyPlaceholder')"
          @input="emitNext"
        >
      </label>

      <label class="rp-field">
        <span class="rp-label">{{ t('roleplaySampleLinesLabel') }}</span>
        <textarea
          v-model="sampleLines"
          rows="2"
          maxlength="240"
          :placeholder="t('roleplaySampleLinesPlaceholder')"
          @input="emitNext"
        />
      </label>
    </div>
  </div>
</template>

<style scoped>
.rp-editor {
  border: 1px solid var(--df-border-soft);
  border-radius: var(--df-radius-md);
  background: color-mix(in srgb, var(--df-surface-raised) 70%, var(--df-surface-1));
  margin: 8px 0 10px;
  overflow: hidden;
}

.rp-toggle {
  width: 100%;
  min-height: 40px;
  padding: 8px 12px;
  border: 0;
  border-radius: 0;
  background: transparent;
  color: var(--df-text);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  text-align: left;
  cursor: pointer;
}

.rp-toggle:hover {
  background: color-mix(in srgb, var(--df-interactive) 7%, transparent);
}

.rp-toggle-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13px;
}

.rp-badge {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 999px;
  color: var(--df-accent-strong);
  background: color-mix(in srgb, var(--df-accent) 14%, transparent);
  border: 1px solid color-mix(in srgb, var(--df-accent) 32%, transparent);
}

.rp-hint-inline {
  font-size: 11.5px;
  color: var(--df-text-muted);
  font-weight: 400;
}

.rp-chevron {
  font-size: 12px;
  color: var(--df-text-muted);
}

.rp-body {
  padding: 10px 12px 12px;
  border-top: 1px solid var(--df-border-soft);
  display: grid;
  gap: 10px;
}

.rp-desc {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--df-text-secondary);
}

.rp-field {
  display: grid;
  gap: 5px;
  margin: 0;
}

.rp-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--df-text);
}

.rp-label small {
  color: var(--df-text-muted);
  font-weight: 400;
  margin-left: 4px;
}

.rp-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.rp-chip {
  min-height: 28px;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--df-border-soft);
  background: var(--df-surface-1);
  color: var(--df-text-secondary);
  font-size: 12px;
  cursor: pointer;
}

.rp-chip.active {
  border-color: var(--df-interactive);
  background: color-mix(in srgb, var(--df-interactive) 18%, var(--df-surface-1));
  color: var(--df-text);
  font-weight: 600;
}

.rp-custom-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 6px;
  margin-top: 2px;
}
</style>
