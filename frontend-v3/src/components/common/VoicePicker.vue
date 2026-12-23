<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Shuffle, Square, Volume2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { configApi } from '@/api/endpoints'
import { useAppLocale } from '@/lib/i18n'
import { browserSpeak, stopBrowserSpeak } from '@/lib/voice'

export interface VoiceArchetypeOption {
  id: string
  archetype_id: string
  gender: 'female' | 'male' | 'neutral'
}

export interface ProviderVoiceOption {
  id: string
  name?: string
}

const props = withDefaults(defineProps<{
  language?: string
  compact?: boolean
  disabled?: boolean
  allowNarrator?: boolean
}>(), {
  language: '',
  compact: false,
  disabled: false,
  allowNarrator: false,
})

const modelValue = defineModel<string>({ default: '' })

const { t } = useAppLocale()
const genderFilter = ref<'all' | 'female' | 'male' | 'neutral'>('all')
const providerVoices = ref<ProviderVoiceOption[]>([])
const backendEnabled = ref(false)
const archetypes = ref<VoiceArchetypeOption[]>([])
const previewingId = ref('')
const previewError = ref('')

let previewAudio: HTMLAudioElement | null = null
let previewUrl = ''
let previewSeq = 0

const DEFAULT_ARCHETYPES: VoiceArchetypeOption[] = [
  { id: 'archetype:female_teen', archetype_id: 'female_teen', gender: 'female' },
  { id: 'archetype:female_youth', archetype_id: 'female_youth', gender: 'female' },
  { id: 'archetype:female_mature', archetype_id: 'female_mature', gender: 'female' },
  { id: 'archetype:female_elder', archetype_id: 'female_elder', gender: 'female' },
  { id: 'archetype:male_teen', archetype_id: 'male_teen', gender: 'male' },
  { id: 'archetype:male_youth', archetype_id: 'male_youth', gender: 'male' },
  { id: 'archetype:male_mature', archetype_id: 'male_mature', gender: 'male' },
  { id: 'archetype:male_elder', archetype_id: 'male_elder', gender: 'male' },
  { id: 'archetype:mysterious', archetype_id: 'mysterious', gender: 'neutral' },
  { id: 'archetype:narrator', archetype_id: 'narrator', gender: 'neutral' },
]

const ARCHETYPE_KEYS: Record<string, string> = {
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

const selected = computed(() => String(modelValue.value || '').trim())

const filteredArchetypes = computed(() => {
  const source = archetypes.value.length ? archetypes.value : DEFAULT_ARCHETYPES
  const allowed = source.filter(item => props.allowNarrator || item.archetype_id !== 'narrator' || selected.value === item.id)
  return genderFilter.value === 'all' ? allowed : allowed.filter(item => item.gender === genderFilter.value)
})

function archetypeLabel(item: VoiceArchetypeOption): string {
  const key = ARCHETYPE_KEYS[item.archetype_id]
  return key ? t(key) : item.archetype_id
}

function selectVoice(id: string) {
  if (props.disabled) return
  modelValue.value = id
}

function pickRandom() {
  if (props.disabled || !filteredArchetypes.value.length) return
  const pool = filteredArchetypes.value.filter(item => item.id !== selected.value)
  const list = pool.length ? pool : filteredArchetypes.value
  const choice = list[Math.floor(Math.random() * list.length)]
  if (choice) modelValue.value = choice.id
}

function stopPreview() {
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
  stopBrowserSpeak()
  previewingId.value = ''
}

async function previewVoice(voiceId: string) {
  if (previewingId.value === voiceId) {
    stopPreview()
    return
  }
  stopPreview()
  const seq = previewSeq
  previewError.value = ''
  previewingId.value = voiceId

  if (!backendEnabled.value) {
    browserSpeak(t('ttsTestText'), () => {
      if (seq === previewSeq && previewingId.value === voiceId) previewingId.value = ''
    })
    return
  }

  try {
    const res = await configApi.ttsPreview(voiceId)
    const blob = await res.blob()
    if (seq !== previewSeq || previewingId.value !== voiceId) return
    previewUrl = URL.createObjectURL(blob)
    const audio = new Audio(previewUrl)
    previewAudio = audio
    audio.onended = () => { if (seq === previewSeq) stopPreview() }
    audio.onerror = () => { if (seq === previewSeq) stopPreview() }
    await audio.play()
  } catch (err) {
    if (seq !== previewSeq) return
    previewError.value = err instanceof Error ? err.message : t('voicePreviewFailed')
    stopPreview()
  }
}

onMounted(async () => {
  try {
    const raw = (await configApi.ttsVoices()) as Record<string, unknown>
    backendEnabled.value = Boolean(raw.backend_enabled && raw.provider !== 'browser')
    if (Array.isArray(raw.archetypes)) {
      archetypes.value = (raw.archetypes as Array<Record<string, unknown>>)
        .map(a => ({
          id: String(a.id || ''),
          archetype_id: String(a.archetype_id || ''),
          gender: (a.gender === 'female' || a.gender === 'male' ? a.gender : 'neutral') as 'female' | 'male' | 'neutral',
        }))
        .filter(a => a.id && a.archetype_id)
    }
    if (Array.isArray(raw.voices)) {
      providerVoices.value = (raw.voices as Array<Record<string, unknown>>)
        .map(v => ({ id: String(v.id || v.voice_id || v.name || ''), name: String(v.name || v.label || v.id || '') }))
        .filter(v => v.id)
    }
  } catch { /* fallback to defaults */ }
})

onBeforeUnmount(stopPreview)
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 space-y-2.5 text-xs" :class="compact ? 'p-2.5' : 'p-3'">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div>
        <strong class="block text-[var(--text-primary)] font-semibold">{{ t('characterVoiceLabel') }}</strong>
        <span class="text-[11px] text-[var(--text-muted)]">{{ t('characterVoiceHint') }}</span>
      </div>
      <div class="flex items-center gap-1.5">
        <DfButton size="xs" variant="outline" :disabled="disabled" @click="pickRandom">
          <Shuffle class="h-3 w-3" /><span>{{ t('voiceRandomPick') }}</span>
        </DfButton>
        <DfButton v-if="selected" size="xs" variant="ghost" :disabled="disabled" @click="selectVoice('')">
          {{ t('voiceUseDefault') }}
        </DfButton>
      </div>
    </div>

    <div class="flex flex-wrap gap-1">
      <button
        v-for="tab in (['all', 'female', 'male', 'neutral'] as const)"
        :key="tab"
        type="button"
        class="h-6 px-2.5 rounded-full border text-[11px] cursor-pointer transition-colors"
        :class="genderFilter === tab
          ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)]'"
        @click="genderFilter = tab"
      >
        {{ tab === 'all' ? t('voiceFilterAll') : tab === 'female' ? t('voiceFilterFemale') : tab === 'male' ? t('voiceFilterMale') : t('voiceFilterNeutral') }}
      </button>
    </div>

    <div class="grid grid-cols-2 sm:grid-cols-3 gap-1.5">
      <div
        v-for="item in filteredArchetypes"
        :key="item.id"
        class="flex items-center rounded-lg border overflow-hidden transition-colors"
        :class="selected === item.id
          ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/50 text-[var(--accent-strong)]'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-primary)]'"
      >
        <button type="button" class="flex-1 h-8 px-2 text-left text-[11.5px] truncate cursor-pointer" :disabled="disabled" @click="selectVoice(item.id)">
          {{ archetypeLabel(item) }}
        </button>
        <button
          type="button"
          class="h-8 w-7 grid place-items-center text-[var(--text-muted)] hover:text-[var(--accent-strong)] cursor-pointer shrink-0"
          :title="previewingId === item.id ? t('stopSpeaking') : t('previewAction')"
          @click="previewVoice(item.id)"
        >
          <Square v-if="previewingId === item.id" class="h-3 w-3" />
          <Volume2 v-else class="h-3.5 w-3.5" />
        </button>
      </div>
    </div>

    <details v-if="providerVoices.length" class="text-[11px] text-[var(--text-muted)]">
      <summary class="cursor-pointer select-none">{{ t('voiceProviderSpecificToggle', { count: providerVoices.length }) }}</summary>
      <div class="grid grid-cols-2 sm:grid-cols-3 gap-1.5 mt-2 max-h-36 overflow-y-auto">
        <div
          v-for="voice in providerVoices"
          :key="voice.id"
          class="flex items-center rounded-lg border overflow-hidden"
          :class="selected === voice.id
            ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/50 text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-primary)]'"
        >
          <button type="button" class="flex-1 h-7 px-2 text-left truncate cursor-pointer" :disabled="disabled" @click="selectVoice(voice.id)">
            {{ voice.name || voice.id }}
          </button>
          <button type="button" class="h-7 w-7 grid place-items-center text-[var(--text-muted)] hover:text-[var(--accent-strong)] cursor-pointer shrink-0" :aria-label="previewingId === voice.id ? t('stopSpeaking') : t('previewAction')" @click="previewVoice(voice.id)">
            <Square v-if="previewingId === voice.id" class="h-3 w-3" />
            <Volume2 v-else class="h-3 w-3" />
          </button>
        </div>
      </div>
    </details>

    <p v-if="previewError" class="text-[11px] text-[var(--danger)]">{{ previewError }}</p>
  </div>
</template>
