<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Image as ImageIcon, Mic, Moon, RotateCcw, Square, Sun, Upload, Volume2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import LocalKokoroCard from './LocalKokoroCard.vue'
import VoiceProfilesCard from './VoiceProfilesCard.vue'
import PluginThemesPicker from '@/components/common/PluginThemesPicker.vue'
import { configApi, pluginsApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAudioPreview } from '@/composables/useAudioPreview'
import { useAppLocale } from '@/lib/i18n'
import { type BackgroundSlot, type PluginThemeEntry, useThemeState } from '@/lib/theme'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import { isGameSectionDirty, isVoiceSectionDirty } from './settingsDirty'
import { resetAssistantGeometry } from '@/features/assistant/useAssistantShell'

const props = defineProps<{
  section: 'game' | 'general' | 'appearance'
}>()

const { locale, t, options: localeOptions } = useAppLocale()
const {
  mode, skin, ornaments, effects, pluginThemes, skins, previews, customFlags, backgroundOptions,
  selectedPresets, backgroundPresets, setThemeMode, setSkin, setOrnaments, setEffects,
  setPluginThemesCatalog, setBackgroundImage, selectBackgroundPreset, resetBackgroundImage, resetAllBackgroundImages,
} = useThemeState()
const store = useSettingsStore()
const toast = useToastStore()
const { playBlob, stopAll: stopAllAudio } = useAudioPreview()

interface VoiceChoiceOption {
  id: string
  name: string
  engine: string
  description: string
}

const autoSpeak = ref(false)
const ttsRate = ref(1.0)
const voiceChoices = ref<VoiceChoiceOption[]>([])
const filteredVoiceChoices = computed(() => {
  const provider = String(store.config.tts_provider || 'browser')
  const matched = voiceChoices.value.filter(v => !v.engine || v.engine === provider)
  return matched.length ? matched : voiceChoices.value
})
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

function gameDefault(key: string, fallback: unknown) {
  return store.config.game_defaults?.[key] ?? fallback
}

function setGameDefault(key: string, val: unknown) {
  if (!store.config.game_defaults) store.config.game_defaults = {}
  store.config.game_defaults[key] = val
}

async function saveGameDefaults(): Promise<boolean> {
  saving.value = true
  try {
    await store.savePatch({
      game_defaults: store.config.game_defaults || {},
      assistant_agent_max_tokens: Number(store.config.assistant_agent_max_tokens || 0),
      assistant_agent_task_max_tokens: Number(store.config.assistant_agent_task_max_tokens || 256000),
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

const isDirty = computed(() => {
  if (!store.loaded) return false
  if (props.section === 'game') return isGameSectionDirty(store.config, store.savedConfig)
  if (props.section === 'general') return isVoiceSectionDirty(store.config, store.savedConfig)
  return false
})

async function save(): Promise<boolean> {
  if (props.section === 'game') return saveGameDefaults()
  if (props.section === 'general') return saveVoice()
  return true
}

function discard() {
  store.revertConfig()
}

defineExpose({ isDirty, saving, save, discard })

async function onBgPick(slot: BackgroundSlot, e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    await setBackgroundImage(slot, file)
    toast.success(t('backgroundUpdated'))
  } catch (err) {
    if (err instanceof Error && err.message === 'image-too-large') {
      toast.error(t('backgroundTooLarge'))
    } else {
      toast.error(errorMessage(err))
    }
  }
}

async function loadSectionData() {
  if (props.section === 'general') {
    if (!voiceChoices.value.length) {
      configApi.ttsVoices().then((res) => {
        voiceChoices.value = (res.voices || [])
          .map(v => ({
            id: String(v.id || v.voice_id || v.name || '').trim(),
            name: String(v.name || v.label || v.id || '').trim(),
            engine: String(v.engine || '').trim(),
            description: String(v.description || '').trim(),
          }))
          .filter(v => Boolean(v.id))
      }).catch(() => {})
    }
  } else if (props.section === 'appearance') {
    void pluginsApi.themes().then(r => {
      setPluginThemesCatalog((r.themes || []) as PluginThemeEntry[])
    }).catch(() => {})
  }
}
watch(() => props.section, (next, prev) => {
  if (prev === 'general') { stopAsrRecording(); stopAllAudio() }
  void loadSectionData()
})
onMounted(() => void loadSectionData())
onBeforeUnmount(() => {
  stopAsrRecording()
  stopAllAudio()
})
</script>

<template>
  <!-- PLAY DEFAULTS & ASSISTANT -->
  <div v-if="section === 'game'" class="space-y-4">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3">
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('gameDefaultsTitle') }}</h3>
      </header>
      <div class="p-4 grid grid-cols-1 sm:grid-cols-2 gap-3.5 text-xs">
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('narrativePerspective') }}</span>
          <DfSelect :model-value="String(gameDefault('narrative_perspective', 'auto'))" size="sm" @update:model-value="setGameDefault('narrative_perspective', $event)">
            <option value="auto">{{ t('perspectiveAuto') }}</option>
            <option value="immersive">{{ t('perspectiveImmersive') }}</option>
            <option value="third_person">{{ t('perspectiveThird') }}</option>
          </DfSelect>
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('storyModeLabel') }}</span>
          <DfSelect :model-value="String(gameDefault('story_mode', 'prose'))" size="sm" @update:model-value="setGameDefault('story_mode', $event)">
            <option value="prose">{{ t('storyModeProse') }}</option>
            <option value="dialogue">{{ t('storyModeDialogue') }}</option>
          </DfSelect>
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('diceRevealMode') }}</span>
          <DfSelect :model-value="String(gameDefault('dice_reveal_mode', 'auto'))" size="sm" @update:model-value="setGameDefault('dice_reveal_mode', $event)">
            <option value="auto">{{ t('diceRevealAuto') }}</option>
            <option value="click">{{ t('diceRevealClick') }}</option>
          </DfSelect>
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('advancementModeLabel') }}</span>
          <DfSelect :model-value="String(gameDefault('advancement_mode', 'milestone'))" size="sm" @update:model-value="setGameDefault('advancement_mode', $event)">
            <option value="milestone">{{ t('advancementMilestone') }}</option>
            <option value="xp">{{ t('advancementXp') }}</option>
          </DfSelect>
        </label>
      </div>
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <strong class="text-[13px] font-medium">{{ t('quickActionsSuggestions') }}</strong>
        <DfSwitch :model-value="Boolean(gameDefault('quick_actions_enabled', true))" @update:model-value="setGameDefault('quick_actions_enabled', $event)" />
      </div>
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <strong class="text-[13px] font-medium">{{ t('pushRoll') }}</strong>
        <DfSwitch :model-value="Boolean(gameDefault('push_enabled', true))" @update:model-value="setGameDefault('push_enabled', $event)" />
      </div>
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <div>
          <strong class="block text-[13px] font-medium">{{ t('pushQuickConfirm') }}</strong>
          <small class="text-xs text-[var(--text-muted)]">{{ t('pushQuickConfirmHint') }}</small>
        </div>
        <DfSwitch :model-value="Boolean(gameDefault('push_quick_confirm', true))" @update:model-value="setGameDefault('push_quick_confirm', $event)" />
      </div>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3">
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('assistantAgentTokens') }}</h3>
        <p class="text-xs text-[var(--text-muted)]">{{ t('assistantAgentTokensHint') }}</p>
      </header>
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <div>
          <strong class="block text-[13px] font-medium">{{ t('assistantAgentReplyBudget') }}</strong>
          <small class="text-xs text-[var(--text-muted)]">{{ t('assistantAgentReplyBudgetHint') }}</small>
        </div>
        <div class="w-36">
          <DfInput type="number" :model-value="Number(store.config.assistant_agent_max_tokens ?? 0)" @update:model-value="store.config.assistant_agent_max_tokens = Number($event) || 0" />
        </div>
      </div>
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <div>
          <strong class="block text-[13px] font-medium">{{ t('assistantAgentTaskBudget') }}</strong>
          <small class="text-xs text-[var(--text-muted)]">{{ t('assistantAgentTaskBudgetHint') }}</small>
        </div>
        <div class="w-36">
          <DfInput type="number" :model-value="Number(store.config.assistant_agent_task_max_tokens ?? 256000)" @update:model-value="store.config.assistant_agent_task_max_tokens = Number($event) || 0" />
        </div>
      </div>
      <footer class="px-4 py-3 bg-[var(--bg-canvas)]/35 flex justify-end">
        <DfButton size="sm" variant="primary" :loading="saving" @click="saveGameDefaults">{{ t('saveAction') }}</DfButton>
      </footer>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3">
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('agentPrefsTitle') }}</h3>
      </header>
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <div>
          <strong class="block text-[13px] font-medium">{{ t('assistantResetPosition') }}</strong>
          <small class="text-xs text-[var(--text-muted)]">{{ t('assistantResetPositionHint') }}</small>
        </div>
        <DfButton size="sm" data-testid="assistant-reset-position" @click="resetAssistantGeometry">
          <RotateCcw class="h-3.5 w-3.5" />
          <span>{{ t('reset') }}</span>
        </DfButton>
      </div>
    </section>
  </div>

  <!-- VOICE, TTS RATE & REAL MIC RECORD ASR TEST -->
  <div v-else-if="section === 'general'" class="space-y-4">
    <datalist id="df-v3-tts-voices">
      <option v-for="v in filteredVoiceChoices" :key="v.id" :value="v.id" :label="v.name && v.name !== v.id ? `${v.name} (${v.id})` : v.id" />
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
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <strong class="text-[13px] font-medium">{{ t('ttsSpeedLabel') }} ({{ ttsRate.toFixed(1) }}×)</strong>
        <input type="range" min="0.5" max="2.5" step="0.1" :value="ttsRate" class="w-40 accent-[var(--accent)]" @input="updateTtsRate(Number(($event.target as HTMLInputElement).value))" />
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
            <option v-for="v in filteredVoiceChoices" :key="v.id" :value="v.id">{{ v.name && v.name !== v.id ? `${v.name} (${v.id})` : v.id }}</option>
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
        <div class="flex items-center gap-2">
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

  <!-- APPEARANCE, VISUAL PREFS, BACKGROUNDS (INCL. LOGIN) & LANGUAGE -->
  <div v-else class="space-y-5">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-5">
      <div class="space-y-2.5">
        <h3 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('appearanceMode') }}</h3>
        <div class="grid grid-cols-2 gap-3">
          <button type="button" class="p-3.5 rounded-xl border text-left space-y-2.5 cursor-pointer transition-colors" :class="mode === 'dark' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'" @click="setThemeMode('dark')">
            <div class="h-12 rounded-lg bg-[#0b0f17] border border-white/10 p-2 flex gap-1.5 overflow-hidden">
              <span class="w-4 rounded bg-white/10 h-full" />
              <span class="flex-1 flex flex-col gap-1">
                <span class="h-2 w-2/3 rounded bg-amber-300/65" />
                <span class="h-1.5 w-full rounded bg-white/15" />
                <span class="h-1.5 w-4/5 rounded bg-white/10" />
              </span>
            </div>
            <div class="flex items-center gap-2">
              <Moon class="h-3.5 w-3.5 text-amber-300" />
              <strong class="text-[13px] font-semibold text-[var(--text-primary)]">{{ t('darkMode') }}</strong>
            </div>
          </button>
          <button type="button" class="p-3.5 rounded-xl border text-left space-y-2.5 cursor-pointer transition-colors" :class="mode === 'light' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'" @click="setThemeMode('light')">
            <div class="h-12 rounded-lg bg-[#f5f2ea] border border-amber-900/15 p-2 flex gap-1.5 overflow-hidden">
              <span class="w-4 rounded bg-amber-900/10 h-full" />
              <span class="flex-1 flex flex-col gap-1">
                <span class="h-2 w-2/3 rounded bg-amber-700/70" />
                <span class="h-1.5 w-full rounded bg-slate-400/40" />
                <span class="h-1.5 w-4/5 rounded bg-slate-400/25" />
              </span>
            </div>
            <div class="flex items-center gap-2">
              <Sun class="h-3.5 w-3.5 text-amber-600" />
              <strong class="text-[13px] font-semibold text-[var(--text-primary)]">{{ t('lightMode') }}</strong>
            </div>
          </button>
        </div>
      </div>

      <div class="space-y-2.5">
        <h3 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('appearanceColor') }}</h3>
        <div class="grid grid-cols-2 sm:grid-cols-3 gap-3">
          <button
            v-for="s in skins"
            :key="s.id"
            type="button"
            class="p-3 rounded-xl border text-left space-y-1.5 cursor-pointer transition-colors"
            :class="skin === s.id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'"
            @click="setSkin(s.id)"
          >
            <span class="flex gap-1.5">
              <i v-for="c in s.swatches" :key="c" class="h-3.5 w-3.5 rounded-full border border-white/20 block" :style="{ background: c }" />
            </span>
            <strong class="block text-xs font-semibold text-[var(--text-primary)]">{{ t(s.nameKey) }}</strong>
            <small class="block text-[11px] text-[var(--text-muted)] line-clamp-1">{{ t(s.descKey) }}</small>
          </button>
        </div>
      </div>

      <!-- Pure-Frontend Craft Controls (Ornaments / Effects) -->
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2 border-t border-[var(--border-subtle)]">
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 flex items-center justify-between gap-2">
          <span class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('ornamentsLabel') }}</span>
          <DfSwitch :model-value="ornaments" @update:model-value="setOrnaments" />
        </div>
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-2">
          <span class="block text-xs font-semibold text-[var(--text-secondary)]">{{ t('effectsLabel') }}</span>
          <div class="grid grid-cols-2 gap-1.5">
            <button type="button" class="h-7 rounded-lg text-xs cursor-pointer" :class="effects === 'full' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="setEffects('full')">{{ t('effectsFull') }}</button>
            <button type="button" class="h-7 rounded-lg text-xs cursor-pointer" :class="effects === 'low' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="setEffects('low')">{{ t('effectsLow') }}</button>
          </div>
        </div>
      </div>

      <div class="space-y-2.5 pt-2 border-t border-[var(--border-subtle)]">
        <h3 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('language') }}</h3>
        <div class="flex flex-wrap gap-2">
          <button
            v-for="opt in localeOptions"
            :key="opt.value"
            type="button"
            class="h-8 px-3 rounded-lg border text-xs font-medium cursor-pointer"
            :class="locale === opt.value
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
            @click="locale = opt.value"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>

      <!-- Installed Plugin Themes -->
      <div v-if="pluginThemes.length" class="pt-2 border-t border-[var(--border-subtle)]">
        <PluginThemesPicker :themes="pluginThemes" variant="pills" show-heading />
      </div>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
      <div class="flex items-center justify-between gap-3">
        <div>
          <h3 class="text-sm font-semibold text-[var(--text-primary)] inline-flex items-center gap-1.5">
            <ImageIcon class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('appearanceBackgrounds') }}</span>
          </h3>
          <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ t('appearanceBackgroundsHint') }}</p>
        </div>
        <DfButton size="xs" @click="resetAllBackgroundImages">
          <RotateCcw class="h-3.5 w-3.5" />
          <span>{{ t('resetAllBackgrounds') }}</span>
        </DfButton>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        <article v-for="opt in backgroundOptions" :key="opt.id" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] overflow-hidden flex flex-col">
          <div class="h-24 bg-cover bg-center p-2 flex justify-end items-start" :style="{ backgroundImage: `url('${previews[opt.id]}')` }">
            <span class="px-2 py-0.5 rounded-full bg-black/70 text-[10px] text-slate-200">
              {{ customFlags[opt.id] ? t('localCustomImage') : t('builtin') }}
            </span>
          </div>
          <div class="px-3 pt-2.5 flex items-center gap-1.5">
            <button
              v-for="preset in backgroundPresets[opt.id]"
              :key="preset.id"
              type="button"
              class="h-9 w-14 shrink-0 rounded-md border bg-cover bg-center cursor-pointer transition-opacity"
              :class="selectedPresets[opt.id] === preset.id && !customFlags[opt.id] ? 'border-[var(--accent-border)] ring-1 ring-[var(--accent-border)] opacity-100' : 'border-[var(--border-subtle)] opacity-75 hover:opacity-100'"
              :title="t(preset.labelKey)"
              :aria-label="`${t(opt.titleKey)} · ${t(preset.labelKey)}`"
              :aria-pressed="selectedPresets[opt.id] === preset.id && !customFlags[opt.id]"
              :data-testid="`background-preset-${opt.id}-${preset.id}`"
              :style="{ backgroundImage: `url('${preset.thumb}')` }"
              @click="selectBackgroundPreset(opt.id, preset.id)"
            />
          </div>
          <div class="p-3 flex-1 flex flex-col justify-between gap-2">
            <div>
              <strong class="block text-xs font-semibold text-[var(--text-primary)]">{{ t(opt.titleKey) }}</strong>
              <small class="text-[11px] text-[var(--text-muted)]">{{ t(opt.descKey) }}</small>
            </div>
            <div class="flex items-center gap-1.5">
              <label class="inline-flex items-center gap-1 h-7 px-2.5 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface-1)] text-[11.5px] font-medium text-[var(--text-primary)] cursor-pointer hover:border-[var(--accent-border)]">
                <Upload class="h-3 w-3" />
                <span>{{ t('chooseImage') }}</span>
                <input type="file" accept="image/jpeg,image/png,image/webp,image/avif" class="hidden" @change="onBgPick(opt.id, $event)" />
              </label>
              <DfButton v-if="customFlags[opt.id] || selectedPresets[opt.id] !== backgroundPresets[opt.id][0]?.id" size="xs" variant="ghost" @click="resetBackgroundImage(opt.id)">{{ t('reset') }}</DfButton>
            </div>
          </div>
        </article>
      </div>
    </section>
  </div>
</template>
