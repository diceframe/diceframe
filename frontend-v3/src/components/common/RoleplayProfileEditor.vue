<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronDown, ChevronRight, Plus, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { useAppLocale } from '@/lib/i18n'

export interface RoleplayProfile {
  speech_styles?: string[]
  catchphrase?: string
  social_tendency?: string
  sample_lines?: string
}

withDefaults(defineProps<{ compact?: boolean }>(), { compact: false })

const modelValue = defineModel<RoleplayProfile | null>({ default: null })

const { t } = useAppLocale()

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
const presetIdSet = new Set<string>(PRESET_STYLES.map(p => p.id))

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
  speechStyles.value = Array.isArray(raw?.speech_styles)
    ? raw.speech_styles.filter(s => typeof s === 'string' && s.trim()).slice(0, MAX_STYLES)
    : []
  catchphrase.value = String(raw?.catchphrase || '')
  socialTendency.value = String(raw?.social_tendency || '')
  sampleLines.value = String(raw?.sample_lines || '')
  if (hasAnyContent(raw)) expanded.value = true
}

watch(modelValue, (val) => {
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
  modelValue.value = hasAnyContent(next) ? next : null
}

function togglePreset(id: string) {
  const idx = speechStyles.value.indexOf(id)
  if (idx >= 0) speechStyles.value.splice(idx, 1)
  else if (speechStyles.value.length < MAX_STYLES) speechStyles.value.push(id)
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
  speechStyles.value = speechStyles.value.filter(item => item !== tag)
  emitNext()
}

const customStyles = computed(() => speechStyles.value.filter(tag => !presetIdSet.has(tag)))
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
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 overflow-hidden text-xs">
    <button
      type="button"
      class="w-full px-3 py-2.5 flex items-center justify-between gap-2 text-left hover:bg-[var(--bg-hover)] cursor-pointer"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      <span class="flex flex-wrap items-center gap-2">
        <strong class="text-[var(--text-primary)] font-semibold">{{ t('roleplayProfileTitle') }}</strong>
        <span v-if="summaryCount > 0" class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] text-[10.5px] font-semibold">
          {{ t('roleplayProfileConfigured', { count: summaryCount }) }}
        </span>
        <span v-else class="text-[11px] text-[var(--text-muted)]">{{ t('roleplayProfileOptionalHint') }}</span>
      </span>
      <ChevronDown v-if="expanded" class="h-3.5 w-3.5 text-[var(--text-muted)]" />
      <ChevronRight v-else class="h-3.5 w-3.5 text-[var(--text-muted)]" />
    </button>

    <div v-if="expanded" class="px-3 pb-3 pt-2 border-t border-[var(--border-subtle)] space-y-2.5">
      <p class="text-[11px] text-[var(--text-muted)] leading-relaxed">{{ t('roleplayProfileDesc') }}</p>

      <div class="space-y-1.5">
        <span class="block text-[11px] font-medium text-[var(--text-secondary)]">
          {{ t('roleplaySpeechStylesLabel') }} ({{ speechStyles.length }}/{{ MAX_STYLES }})
        </span>
        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="item in PRESET_STYLES"
            :key="item.id"
            type="button"
            class="h-6 px-2.5 rounded-full border text-[11px] cursor-pointer disabled:opacity-45"
            :class="speechStyles.includes(item.id)
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
            :disabled="!speechStyles.includes(item.id) && speechStyles.length >= MAX_STYLES"
            @click="togglePreset(item.id)"
          >
            {{ t(item.labelKey) }}
          </button>
          <button
            v-for="tag in customStyles"
            :key="tag"
            type="button"
            class="h-6 px-2.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold text-[11px] inline-flex items-center gap-1 cursor-pointer"
            @click="removeStyle(tag)"
          >
            <span>{{ tag }}</span>
            <X class="h-3 w-3" />
          </button>
        </div>
        <div class="flex gap-1.5">
          <DfInput
            v-model="customStyleInput"
            :disabled="speechStyles.length >= MAX_STYLES"
            :placeholder="t('roleplayCustomStylePlaceholder')"
            class="flex-1"
            @keydown.enter.prevent="addCustomStyle"
          />
          <DfButton size="xs" variant="outline" :disabled="!customStyleInput.trim() || speechStyles.length >= MAX_STYLES" @click="addCustomStyle">
            <Plus class="h-3 w-3" /><span>{{ t('roleplayAddTag') }}</span>
          </DfButton>
        </div>
      </div>

      <div class="space-y-1">
        <label class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('roleplayCatchphraseLabel') }}</label>
        <DfInput v-model="catchphrase" :placeholder="t('roleplayCatchphrasePlaceholder')" @update:model-value="emitNext" />
      </div>

      <div class="space-y-1">
        <label class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('roleplaySocialTendencyLabel') }}</label>
        <DfInput v-model="socialTendency" :placeholder="t('roleplaySocialTendencyPlaceholder')" @update:model-value="emitNext" />
      </div>

      <div class="space-y-1">
        <label class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('roleplaySampleLinesLabel') }}</label>
        <textarea
          v-model="sampleLines"
          rows="2"
          maxlength="240"
          :placeholder="t('roleplaySampleLinesPlaceholder')"
          class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2 text-xs text-[var(--text-primary)] outline-none"
          @input="emitNext"
        />
      </div>
    </div>
  </div>
</template>
