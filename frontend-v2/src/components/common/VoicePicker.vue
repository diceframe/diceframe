<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { NButton, NIcon } from 'naive-ui'
import { ShuffleOutline, StopCircleOutline, VolumeHighOutline } from '@vicons/ionicons5'
import { speechApi } from '@/api/speech'
import type { TtsVoiceArchetype, TtsVoiceCatalog, TtsVoiceProfile } from '@/api/types'
import { useLocale } from '@/composables/useLocale'
import { speechLocaleTag, type MessageKey } from '@/i18n'
import { ttsSpeak, ttsStop } from '@/utils/tts'

const props = withDefaults(defineProps<{
  modelValue?: string | null
  language?: string
  compact?: boolean
  disabled?: boolean
  /** Exclude narrator when picking for a playable character unless already selected. */
  allowNarrator?: boolean
}>(), {
  modelValue: '',
  language: '',
  compact: false,
  disabled: false,
  allowNarrator: false,
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

const { t, locale } = useLocale()
const catalog = ref<TtsVoiceCatalog | null>(null)
const genderFilter = ref<'all' | 'female' | 'male' | 'neutral'>('all')
const previewingId = ref('')
const previewError = ref('')
let previewAudio: HTMLAudioElement | null = null
let previewUrl = ''

const DEFAULT_ARCHETYPES: TtsVoiceArchetype[] = [
  { id: 'archetype:female_teen', archetype_id: 'female_teen', gender: 'female', age_group: 'teen', browser_pitch: 1.35, browser_rate: 1.06, browser_tokens: [] },
  { id: 'archetype:female_youth', archetype_id: 'female_youth', gender: 'female', age_group: 'youth', browser_pitch: 1.18, browser_rate: 1.0, browser_tokens: [] },
  { id: 'archetype:female_mature', archetype_id: 'female_mature', gender: 'female', age_group: 'mature', browser_pitch: 1.02, browser_rate: 0.95, browser_tokens: [] },
  { id: 'archetype:female_elder', archetype_id: 'female_elder', gender: 'female', age_group: 'elder', browser_pitch: 0.88, browser_rate: 0.88, browser_tokens: [] },
  { id: 'archetype:male_teen', archetype_id: 'male_teen', gender: 'male', age_group: 'teen', browser_pitch: 1.22, browser_rate: 1.05, browser_tokens: [] },
  { id: 'archetype:male_youth', archetype_id: 'male_youth', gender: 'male', age_group: 'youth', browser_pitch: 1.04, browser_rate: 1.0, browser_tokens: [] },
  { id: 'archetype:male_mature', archetype_id: 'male_mature', gender: 'male', age_group: 'mature', browser_pitch: 0.85, browser_rate: 0.95, browser_tokens: [] },
  { id: 'archetype:male_elder', archetype_id: 'male_elder', gender: 'male', age_group: 'elder', browser_pitch: 0.72, browser_rate: 0.86, browser_tokens: [] },
  { id: 'archetype:mysterious', archetype_id: 'mysterious', gender: 'neutral', age_group: 'adult', browser_pitch: 0.82, browser_rate: 0.9, browser_tokens: [] },
  { id: 'archetype:narrator', archetype_id: 'narrator', gender: 'neutral', age_group: 'adult', browser_pitch: 0.95, browser_rate: 0.96, browser_tokens: [] },
]

const selected = computed(() => String(props.modelValue || '').trim())
const effectiveLanguage = computed(() => props.language || speechLocaleTag(locale.value))

const archetypes = computed<TtsVoiceArchetype[]>(() => {
  const source = catalog.value?.archetypes?.length ? catalog.value.archetypes : DEFAULT_ARCHETYPES
  return source.filter(item => props.allowNarrator || item.archetype_id !== 'narrator' || selected.value === item.id)
})

const visibleArchetypes = computed(() => (
  genderFilter.value === 'all'
    ? archetypes.value
    : archetypes.value.filter(item => item.gender === genderFilter.value)
))

const providerVoices = computed<TtsVoiceProfile[]>(() => catalog.value?.voices || [])

const ARCHETYPE_LABEL_KEYS: Record<string, MessageKey> = {
  narrator: 'voiceArchetypeNarrator',
  female_teen: 'voiceArchetypeFemaleTeen',
  female_youth: 'voiceArchetypeFemaleYouth',
  female_mature: 'voiceArchetypeFemaleMature',
  female_elder: 'voiceArchetypeFemaleElder',
  male_teen: 'voiceArchetypeMaleTeen',
  male_youth: 'voiceArchetypeMaleYouth',
  male_mature: 'voiceArchetypeMaleMature',
  male_elder: 'voiceArchetypeMaleElder',
  mysterious: 'voiceArchetypeMysterious',
}

function archetypeLabel(item: TtsVoiceArchetype): string {
  const key = ARCHETYPE_LABEL_KEYS[item.archetype_id]
  return key ? t(key) : item.archetype_id
}

function selectVoice(id: string): void {
  if (props.disabled) return
  emit('update:modelValue', id)
}

function pickRandom(): void {
  if (props.disabled || !visibleArchetypes.value.length) return
  const pool = visibleArchetypes.value.filter(item => item.id !== selected.value)
  const list = pool.length ? pool : visibleArchetypes.value
  const choice = list[Math.floor(Math.random() * list.length)]
  if (choice) emit('update:modelValue', choice.id)
}

let previewSeq = 0

function stopPreview(): void {
  previewSeq += 1
  if (previewAudio) {
    previewAudio.onended = null
    previewAudio.onerror = null
    previewAudio.pause()
    previewAudio = null
  }
  if (previewUrl) {
    URL.revokeObjectURL(previewUrl)
    previewUrl = ''
  }
  ttsStop()
  previewingId.value = ''
}

async function previewVoice(voiceId: string): Promise<void> {
  if (previewingId.value === voiceId) {
    stopPreview()
    return
  }
  stopPreview()
  const seq = previewSeq
  previewError.value = ''
  previewingId.value = voiceId
  const backendEnabled = Boolean(catalog.value?.backend_enabled && catalog.value?.provider !== 'browser')
  if (!backendEnabled) {
    ttsSpeak(t('ttsTestText'), `preview:${voiceId}`, {
      lang: effectiveLanguage.value,
      voice: voiceId,
      onEnd: () => {
        if (seq === previewSeq && previewingId.value === voiceId) previewingId.value = ''
      },
    })
    return
  }
  try {
    const blob = await speechApi.preview({
      voice: voiceId,
      language: effectiveLanguage.value,
      speed: 1,
    })
    if (seq !== previewSeq || previewingId.value !== voiceId) return
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl)
      previewUrl = ''
    }
    previewUrl = URL.createObjectURL(blob)
    const audio = new Audio(previewUrl)
    previewAudio = audio
    audio.onended = () => { if (seq === previewSeq) stopPreview() }
    audio.onerror = () => { if (seq === previewSeq) stopPreview() }
    await audio.play()
  } catch (cause: unknown) {
    if (seq !== previewSeq) return
    previewError.value = cause instanceof Error ? cause.message : String(cause || t('voicePreviewFailed'))
    stopPreview()
  }
}

onMounted(async () => {
  try {
    catalog.value = await speechApi.voices()
  } catch {
    catalog.value = null
  }
})

onBeforeUnmount(stopPreview)
</script>

<template>
  <div class="voice-picker" :class="{ compact }" data-testid="voice-picker">
    <div class="voice-picker-head">
      <div class="voice-picker-title">
        <strong>{{ t('characterVoiceLabel') }}</strong>
        <small>{{ t('characterVoiceHint') }}</small>
      </div>
      <div class="voice-picker-tools">
        <NButton size="tiny" secondary :disabled="disabled" @click="pickRandom">
          <template #icon><NIcon :component="ShuffleOutline" /></template>
          {{ t('voiceRandomPick') }}
        </NButton>
        <NButton v-if="selected" size="tiny" quaternary :disabled="disabled" @click="selectVoice('')">
          {{ t('voiceUseDefault') }}
        </NButton>
      </div>
    </div>

    <div class="voice-gender-filters" role="group">
      <button
        v-for="tab in (['all', 'female', 'male', 'neutral'] as const)"
        :key="tab"
        type="button"
        :aria-pressed="genderFilter === tab"
        :class="{ active: genderFilter === tab }"
        @click="genderFilter = tab"
      >
        {{ t(tab === 'all' ? 'voiceFilterAll' : tab === 'female' ? 'voiceFilterFemale' : tab === 'male' ? 'voiceFilterMale' : 'voiceFilterNeutral') }}
      </button>
    </div>

    <div class="voice-archetype-grid">
      <div
        v-for="item in visibleArchetypes"
        :key="item.id"
        class="voice-chip"
        :class="{ selected: selected === item.id }"
        :data-testid="`voice-option-${item.archetype_id}`"
      >
        <button type="button" class="voice-chip-select" :disabled="disabled" @click="selectVoice(item.id)">
          <span>{{ archetypeLabel(item) }}</span>
        </button>
        <button
          type="button"
          class="voice-chip-preview"
          :aria-label="previewingId === item.id ? t('ttsStop') : t('ttsPreview')"
          :title="previewingId === item.id ? t('ttsStop') : t('ttsPreview')"
          @click="previewVoice(item.id)"
        >
          <NIcon :component="previewingId === item.id ? StopCircleOutline : VolumeHighOutline" :size="15" />
        </button>
      </div>
    </div>

    <details v-if="providerVoices.length" class="voice-advanced-list">
      <summary>{{ t('voiceProviderSpecificToggle', { count: providerVoices.length }) }}</summary>
      <div class="voice-provider-grid">
        <div
          v-for="voice in providerVoices"
          :key="voice.id"
          class="voice-chip"
          :class="{ selected: selected === voice.id }"
        >
          <button type="button" class="voice-chip-select" :disabled="disabled" @click="selectVoice(voice.id)">
            <span>{{ voice.name || voice.id }}</span>
          </button>
          <button
            type="button"
            class="voice-chip-preview"
            :aria-label="previewingId === voice.id ? t('ttsStop') : t('ttsPreview')"
            :title="previewingId === voice.id ? t('ttsStop') : t('ttsPreview')"
            @click="previewVoice(voice.id)"
          >
            <NIcon :component="previewingId === voice.id ? StopCircleOutline : VolumeHighOutline" :size="15" />
          </button>
        </div>
      </div>
    </details>

    <p v-if="previewError" class="voice-picker-error" role="alert">{{ previewError }}</p>
  </div>
</template>

<style scoped>
.voice-picker { display: grid; gap: .6rem; padding: .75rem .85rem; border: 1px solid var(--df-border-soft); border-radius: 12px; background: var(--df-surface-2); }
.voice-picker.compact { padding: .6rem .7rem; }
.voice-picker-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: .5rem; }
.voice-picker-title { display: grid; gap: 2px; }
.voice-picker-title strong { font-size: .88rem; color: var(--df-text); }
.voice-picker-title small { font-size: .75rem; color: var(--df-text-muted); }
.voice-picker-tools { display: flex; align-items: center; gap: .35rem; }
.voice-gender-filters { display: flex; flex-wrap: wrap; gap: .35rem; }
.voice-gender-filters button { min-height: 28px; padding: 3px 10px; border: 1px solid var(--df-border-soft); border-radius: 999px; background: transparent; color: var(--df-text-muted); font-size: .76rem; cursor: pointer; }
.voice-gender-filters button.active { border-color: var(--df-interactive); background: color-mix(in srgb, var(--df-interactive) 14%, var(--df-surface-1)); color: var(--df-text); font-weight: 600; }
.voice-archetype-grid, .voice-provider-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: .4rem; }
.voice-chip { display: grid; grid-template-columns: minmax(0, 1fr) 30px; align-items: stretch; border: 1px solid var(--df-border-soft); border-radius: 9px; background: var(--df-surface-1); overflow: hidden; transition: border-color .15s ease; }
.voice-chip:hover { border-color: color-mix(in srgb, var(--df-interactive) 45%, var(--df-border-soft)); }
.voice-chip.selected { border-color: var(--df-interactive); background: color-mix(in srgb, var(--df-interactive) 14%, var(--df-surface-1)); box-shadow: 0 0 0 1px var(--df-interactive); }
.voice-chip-select { min-height: 34px; padding: 4px 8px; border: 0; background: transparent; color: var(--df-text); text-align: left; font-size: .8rem; cursor: pointer; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.voice-chip.selected .voice-chip-select { color: var(--df-interactive-strong); font-weight: 600; }
.voice-chip-preview { display: inline-flex; align-items: center; justify-content: center; border: 0; background: transparent; color: var(--df-text-muted); cursor: pointer; }
.voice-chip-preview:hover { color: var(--df-interactive-strong); }
.voice-chip.selected .voice-chip-preview { color: var(--df-interactive-strong); }
.voice-advanced-list { font-size: .78rem; color: var(--df-text-muted); }
.voice-advanced-list summary { cursor: pointer; user-select: none; margin-bottom: .45rem; }
.voice-picker-error { margin: 0; font-size: .76rem; color: var(--df-danger-strong, #b91c1c); }
@media (max-width: 900px) {
  .voice-archetype-grid, .voice-provider-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 760px) {
  .voice-picker button { height: auto; min-height: 44px; }
  .voice-chip { grid-template-columns: minmax(0, 1fr) 44px; }
}
@media (max-width: 480px) {
  .voice-archetype-grid, .voice-provider-grid { grid-template-columns: minmax(0, 1fr); }
}
</style>
