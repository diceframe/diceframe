<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { Mic, Square, Volume2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import LocalKokoroCard from './LocalKokoroCard.vue'
import VoiceProfilesCard from './VoiceProfilesCard.vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAudioPreview } from '@/composables/useAudioPreview'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import {
  filterVoiceChoicesForProvider,
  voiceChoiceLabel,
  type VoiceChoiceOption,
} from './voiceChoices'

const props = defineProps<{
  voiceChoices: VoiceChoiceOption[]
}>()

const { locale, t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()
const { playBlob, stopAll: stopAllAudio } = useAudioPreview()

const autoSpeak = ref(false)
const ttsRate = ref(1.0)
const filteredVoiceChoices = computed(() =>
  filterVoiceChoicesForProvider(props.voiceChoices, store.config.tts_provider),
)
const voiceRoleFields = computed(() => [
  { key: 'tts_default_voice' as const, label: t('ttsDefaultVoice'), emptyLabel: t('voicePickPreset'), allowClear: false, placeholder: '' },
  { key: 'tts_gm_voice' as const, label: t('ttsGmVoice'), emptyLabel: t('ttsFollowDefault'), allowClear: true, placeholder: t('ttsFollowDefault') },
  { key: 'tts_player_voice' as const, label: t('ttsPlayerVoice'), emptyLabel: t('ttsFollowDefault'), allowClear: true, placeholder: t('ttsFollowDefault') },
])
function onVoicePresetChange(key: 'tts_default_voice' | 'tts_gm_voice' | 'tts_player_voice', allowClear: boolean, val: unknown) {
  const next = String(val || '')
  if (allowClear || next) store.config[key] = next
}
try {
  autoSpeak.value = localStorage.getItem('trpg_auto_speak_gm') === '1'
  const savedRate = Number(localStorage.getItem('trpg_tts_rate'))
  if (Number.isFinite(savedRate) && savedRate >= 0.5 && savedRate <= 3) ttsRate.value = savedRate
} catch { /* ignore */ }

function toggleAutoSpeak(val: boolean) {
  autoSpeak.value = val
  try { localStorage.setItem('trpg_auto_speak_gm', val ? '1' : '0') } catch { /* ignore */ }
}

function updateTtsRate(val: number) {
  ttsRate.value = val
  try { localStorage.setItem('trpg_tts_rate', String(val)) } catch { /* ignore */ }
}

const saving = ref(false)
const testingVoice = ref(false)
const testingAsr = ref(false)
const recordingAsr = ref(false)
let mediaRecorder: MediaRecorder | null = null
let activeStream: MediaStream | null = null
let audioChunks: Blob[] = []
let asrAborted = false

function stopAsrRecording() {
  asrAborted = true
  recordingAsr.value = false
  if (mediaRecorder && mediaRecorder.state !== 'inactive') {
    try { mediaRecorder.stop() } catch { /* ignore */ }
  }
  activeStream?.getTracks().forEach(tr => tr.stop())
  activeStream = null
}

async function playAudioBlob(blob: Blob) {
  await playBlob(blob, ttsRate.value)
}

async function persistVoiceConfigSilently(): Promise<boolean> {
  try {
    await store.savePatch({
      tts_default_voice: store.config.tts_default_voice || '',
      tts_gm_voice: store.config.tts_gm_voice || '',
      tts_player_voice: store.config.tts_player_voice || '',
    })
    return true
  } catch (err) {
    toast.error(errorMessage(err))
    return false
  }
}

async function previewTtsVoice() {
  testingVoice.value = true
  try {
    if (!(await persistVoiceConfigSilently())) return
    const res = await configApi.ttsPreview(String(store.config.tts_default_voice || ''))
    await playAudioBlob(await res.blob())
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    testingVoice.value = false
  }
}

async function toggleAsrRecordTest() {
  if (recordingAsr.value && mediaRecorder) {
    asrAborted = false
    mediaRecorder.stop()
    recordingAsr.value = false
    return
  }
  testingAsr.value = true
  try {
    if (!(await persistVoiceConfigSilently())) return
    asrAborted = false
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    activeStream = stream
    audioChunks = []
    mediaRecorder = new MediaRecorder(stream)
    mediaRecorder.ondataavailable = (e) => { if (e.data.size > 0) audioChunks.push(e.data) }
    mediaRecorder.onstop = async () => {
      stream.getTracks().forEach(tr => tr.stop())
      activeStream = null
      if (asrAborted || !audioChunks.length) return
      testingAsr.value = true
      try {
        const blob = new Blob(audioChunks, { type: mediaRecorder?.mimeType || 'audio/webm' })
        const res = await configApi.asrTest(blob, locale.value)
        if (res.ok !== false) toast.success(res.text || res.message || t('testSucceeded'))
        else toast.error(res.error || t('testFailed'))
      } catch (err) {
        toast.error(errorMessage(err))
      } finally {
        testingAsr.value = false
      }
    }
    mediaRecorder.start()
    recordingAsr.value = true
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    testingAsr.value = false
  }
}

async function saveVoice(): Promise<boolean> {
  saving.value = true
  try {
    await store.savePatch({
      tts_default_voice: store.config.tts_default_voice || '',
      tts_gm_voice: store.config.tts_gm_voice || '',
      tts_player_voice: store.config.tts_player_voice || '',
    })
    toast.success(t('settingsSaved'))
    return true
  } catch (err) {
    toast.error(errorMessage(err))
    return false
  } finally {
    saving.value = false
  }
}

defineExpose({ saving, save: saveVoice })

onBeforeUnmount(() => {
  stopAsrRecording()
  stopAllAudio()
})
</script>

<template>
  <!-- VOICE, TTS RATE & REAL MIC RECORD ASR TEST -->
  <div class="space-y-4">
    <datalist id="df-v3-tts-voices">
      <option v-for="v in filteredVoiceChoices" :key="v.id" :value="v.id" :label="voiceChoiceLabel(v)" />
    </datalist>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3">
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('ttsSettings') }}</h3>
        <p class="text-xs text-[var(--text-muted)]">{{ t('ttsSettingsHint') }}</p>
      </header>
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <div>
          <strong class="block text-[13px] font-medium">{{ t('ttsAutoSpeak') }}</strong>
          <small class="text-xs text-[var(--text-muted)]">{{ t('ttsAutoSpeakHint') }}</small>
        </div>
        <DfSwitch :model-value="autoSpeak" @update:model-value="toggleAutoSpeak" />
      </div>
      <div class="px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
        <strong class="text-[13px] font-medium">{{ t('ttsSpeedLabel') }} ({{ ttsRate.toFixed(1) }}×)</strong>
        <input type="range" min="0.5" max="2.5" step="0.1" :value="ttsRate" class="w-full sm:w-40 accent-[var(--accent)]" @input="updateTtsRate(Number(($event.target as HTMLInputElement).value))" />
      </div>
      <div
        v-for="field in voiceRoleFields"
        :key="field.key"
        class="px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
      >
        <strong class="text-[13px] font-medium shrink-0">{{ field.label }}</strong>
        <div class="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 w-full sm:w-auto sm:max-w-[440px]">
          <DfSelect
            v-if="filteredVoiceChoices.length"
            :model-value="filteredVoiceChoices.some(v => v.id === store.config[field.key]) ? String(store.config[field.key] || '') : ''"
            size="sm"
            class="sm:w-56"
            @update:model-value="onVoicePresetChange(field.key, field.allowClear, $event)"
          >
            <option value="">{{ field.emptyLabel }}</option>
            <option v-for="v in filteredVoiceChoices" :key="v.id" :value="v.id">{{ voiceChoiceLabel(v) }}</option>
          </DfSelect>
          <input
            v-model="store.config[field.key]"
            list="df-v3-tts-voices"
            :placeholder="field.placeholder"
            class="h-9 w-full sm:w-44 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs font-mono text-[var(--text-primary)] outline-none"
          />
        </div>
      </div>
      <footer class="px-4 py-3 bg-[var(--bg-canvas)]/35 flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <DfButton size="sm" variant="outline" :loading="testingVoice" @click="previewTtsVoice">
            <Volume2 class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('previewVoice') }}</span>
          </DfButton>
          <DfButton size="sm" :variant="recordingAsr ? 'danger' : 'outline'" :loading="testingAsr" @click="toggleAsrRecordTest">
            <Square v-if="recordingAsr" class="h-3.5 w-3.5" />
            <Mic v-else class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ recordingAsr ? t('stopSpeaking') : t('testAsr') }}</span>
          </DfButton>
        </div>
        <DfButton size="sm" variant="primary" :loading="saving" @click="saveVoice">{{ t('saveAction') }}</DfButton>
      </footer>
    </section>

    <!-- Character Voice Profiles -->
    <VoiceProfilesCard :tts-rate="ttsRate" :on-before-test="persistVoiceConfigSilently" />

    <!-- Local Kokoro TTS Engine Lifecycle -->
    <LocalKokoroCard
      :on-before-test="persistVoiceConfigSilently"
      :tts-rate="ttsRate"
      :default-voice="String(store.config.tts_default_voice || '')"
    />
  </div>
</template>
