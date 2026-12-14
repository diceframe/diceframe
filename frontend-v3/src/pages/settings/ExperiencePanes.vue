<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Image as ImageIcon, Mic, Moon, Plus, RotateCcw, Square, Sun, Trash2, Upload, Volume2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { configApi, pluginsApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { type BackgroundSlot, useThemeState } from '@/lib/theme'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  section: 'game' | 'general' | 'appearance'
}>()

const { locale, t, options: localeOptions } = useAppLocale()
const {
  mode, skin, iconStyle, ornaments, effects, skins, previews, customFlags, backgroundOptions,
  setThemeMode, setSkin, setIconStyle, setOrnaments, setEffects, setBackgroundImage, resetBackgroundImage, resetAllBackgroundImages,
} = useThemeState()
const store = useSettingsStore()
const toast = useToastStore()

const autoSpeak = ref(false)
const ttsRate = ref(1.0)
const voiceChoices = ref<string[]>([])
const voiceProfiles = ref<Array<Record<string, unknown>>>([])
const newProfileName = ref('')
const newProfileVoice = ref('')
const profileBusy = ref(false)
const localTtsStatus = ref<Record<string, unknown> | null>(null)
const localTtsBusy = ref(false)
const pluginThemes = ref<Array<Record<string, unknown>>>([])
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

function gameDefault(key: string, fallback: unknown) {
  return store.config.game_defaults?.[key] ?? fallback
}

function setGameDefault(key: string, val: unknown) {
  if (!store.config.game_defaults) store.config.game_defaults = {}
  store.config.game_defaults[key] = val
}

async function saveGameDefaults() {
  saving.value = true
  try {
    await store.savePatch({
      game_defaults: store.config.game_defaults || {},
      assistant_agent_max_tokens: Number(store.config.assistant_agent_max_tokens || 0),
      assistant_agent_task_max_tokens: Number(store.config.assistant_agent_task_max_tokens || 256000),
    })
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}

async function previewTtsVoice() {
  testingVoice.value = true
  let url = ''
  try {
    const res = await configApi.ttsPreview(String(store.config.tts_default_voice || ''))
    const blob = await res.blob()
    url = URL.createObjectURL(blob)
    const audio = new Audio(url)
    audio.playbackRate = ttsRate.value
    const cleanup = () => { if (url) { URL.revokeObjectURL(url); url = '' } }
    audio.onended = cleanup
    audio.onerror = cleanup
    await audio.play()
  } catch (err) {
    if (url) URL.revokeObjectURL(url)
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
  try {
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
        const res = await configApi.asrTest(blob)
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
  }
}

async function saveVoice() {
  saving.value = true
  try {
    await store.savePatch({
      tts_default_voice: store.config.tts_default_voice || '',
      tts_gm_voice: store.config.tts_gm_voice || '',
      tts_player_voice: store.config.tts_player_voice || '',
    })
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}

async function onBgPick(slot: BackgroundSlot, e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    await setBackgroundImage(slot, file)
    toast.success(t('backgroundUpdated'))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function loadVoiceProfiles() {
  try { const res = await configApi.ttsProfiles(); voiceProfiles.value = Array.isArray(res.profiles) ? res.profiles : [] } catch { voiceProfiles.value = [] }
}
async function addVoiceProfile() {
  if (!newProfileName.value.trim()) return
  profileBusy.value = true
  try {
    await configApi.createTtsProfile({ name: newProfileName.value.trim(), label: newProfileName.value.trim(), voice: newProfileVoice.value.trim() || String(store.config.tts_default_voice || '') })
    newProfileName.value = ''; newProfileVoice.value = ''; await loadVoiceProfiles(); toast.success(t('settingsSaved'))
  } catch (err) { toast.error(errorMessage(err)) } finally { profileBusy.value = false }
}
async function removeVoiceProfile(id: string) {
  if (!id) return
  profileBusy.value = true
  try { await configApi.deleteTtsProfile(id); await loadVoiceProfiles(); toast.success(t('deleted')) } catch (err) { toast.error(errorMessage(err)) } finally { profileBusy.value = false }
}
async function refreshLocalTts() {
  try { localTtsStatus.value = await configApi.ttsLocalStatus() } catch { localTtsStatus.value = null }
}
async function runLocalTtsOp(op: 'runtime' | 'model' | 'uninstall') {
  if (op === 'uninstall' && !(await toast.confirm({ title: t('delete'), content: t('ttsLocalUninstall'), danger: true }))) return
  localTtsBusy.value = true
  try {
    if (op === 'runtime') await configApi.ttsLocalInstallRuntime()
    else if (op === 'model') await configApi.ttsLocalInstallModel()
    else await configApi.ttsLocalUninstallModel()
    toast.success(t('settingsSaved')); await refreshLocalTts()
  } catch (err) { toast.error(errorMessage(err)) } finally { localTtsBusy.value = false }
}
async function uploadLocalTtsArchive(ev: Event) {
  const f = (ev.target as HTMLInputElement).files?.[0]
  if (!f) return
  localTtsBusy.value = true
  try {
    const form = new FormData(); form.append('file', f)
    await configApi.ttsLocalInstallArchive(form); toast.success(t('importSuccess')); await refreshLocalTts()
  } catch (err) { toast.error(errorMessage(err)) } finally { localTtsBusy.value = false; (ev.target as HTMLInputElement).value = '' }
}

async function loadSectionData() {
  if (props.section === 'general') {
    if (!voiceChoices.value.length) {
      configApi.ttsVoices().then(res => { voiceChoices.value = (res.voices || []).map(v => String(v.id || v.name || '')).filter(Boolean) }).catch(() => {})
    }
    void loadVoiceProfiles()
    void refreshLocalTts()
  } else if (props.section === 'appearance' && !pluginThemes.value.length) {
    void pluginsApi.themes().then(r => { pluginThemes.value = r.themes || [] }).catch(() => {})
  }
}
watch(() => props.section, (next, prev) => {
  if (prev === 'general') stopAsrRecording()
  void loadSectionData()
})
onMounted(() => void loadSectionData())
onBeforeUnmount(stopAsrRecording)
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
  </div>

  <!-- VOICE, TTS RATE & REAL MIC RECORD ASR TEST -->
  <div v-else-if="section === 'general'" class="space-y-4">
    <datalist id="df-v3-tts-voices">
      <option v-for="v in voiceChoices" :key="v" :value="v" />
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
      <div class="px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <strong class="text-[13px] font-medium">{{ t('ttsDefaultVoice') }}</strong>
        <input v-model="store.config.tts_default_voice" list="df-v3-tts-voices" class="h-10 w-full sm:w-64 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-sm text-[var(--text-primary)] outline-none" />
      </div>
      <div class="px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <strong class="text-[13px] font-medium">{{ t('ttsGmVoice') }}</strong>
        <input v-model="store.config.tts_gm_voice" list="df-v3-tts-voices" :placeholder="t('ttsFollowDefault')" class="h-10 w-full sm:w-64 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-sm text-[var(--text-primary)] outline-none" />
      </div>
      <div class="px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <strong class="text-[13px] font-medium">{{ t('ttsPlayerVoice') }}</strong>
        <input v-model="store.config.tts_player_voice" list="df-v3-tts-voices" :placeholder="t('ttsFollowDefault')" class="h-10 w-full sm:w-64 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-sm text-[var(--text-primary)] outline-none" />
      </div>
      <footer class="px-4 py-3 bg-[var(--bg-canvas)]/35 flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <DfButton size="sm" variant="outline" :loading="testingVoice" @click="previewTtsVoice">
            <Volume2 class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('previewVoice') }}</span>
          </DfButton>
          <DfButton size="sm" :variant="recordingAsr ? 'danger' : 'outline'" :loading="testingVoice" @click="toggleAsrRecordTest">
            <Square v-if="recordingAsr" class="h-3.5 w-3.5" />
            <Mic v-else class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ recordingAsr ? t('stopSpeaking') : t('testAsr') }}</span>
          </DfButton>
        </div>
        <DfButton size="sm" variant="primary" :loading="saving" @click="saveVoice">{{ t('saveAction') }}</DfButton>
      </footer>
    </section>

    <!-- Character Voice Profiles -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3 flex items-center justify-between gap-2">
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('ttsProfilesTitle') }}</h3>
        <span class="text-xs font-mono text-[var(--text-muted)]">{{ voiceProfiles.length }}</span>
      </header>
      <div class="p-4 space-y-2.5">
        <div class="grid grid-cols-1 sm:grid-cols-[1fr_1fr_auto] gap-2">
          <DfInput v-model="newProfileName" :placeholder="t('ttsVoiceNamePlaceholder')" />
          <input
            v-model="newProfileVoice"
            list="df-v3-tts-voices"
            :placeholder="t('ttsVoiceIdPlaceholder')"
            class="h-10 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
          />
          <DfButton size="sm" variant="primary" :loading="profileBusy" :disabled="!newProfileName.trim()" @click="addVoiceProfile">
            <Plus class="h-3.5 w-3.5" />
            <span>{{ t('ttsAddProfile') }}</span>
          </DfButton>
        </div>
        <p v-if="!voiceProfiles.length" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
        <div v-else class="space-y-1.5">
          <div
            v-for="(prof, idx) in voiceProfiles"
            :key="String(prof.id || idx)"
            class="flex items-center justify-between gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 text-xs"
          >
            <div class="min-w-0">
              <strong class="block text-[var(--text-primary)] truncate">{{ prof.name || prof.label || prof.id }}</strong>
              <small class="font-mono text-[11px] text-[var(--text-muted)] truncate">{{ prof.voice || prof.voice_id || prof.provider || '' }}</small>
            </div>
            <DfButton v-if="prof.id" size="xs" variant="danger" :loading="profileBusy" @click="removeVoiceProfile(String(prof.id))">
              <Trash2 class="h-3 w-3" />
            </DfButton>
          </div>
        </div>
      </div>
    </section>

    <!-- Local Kokoro TTS Engine Lifecycle -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('settingsLocalTtsTitle') }}</h3>
          <p class="text-xs text-[var(--text-muted)] font-mono">
            {{ localTtsStatus ? JSON.stringify(localTtsStatus.model || localTtsStatus.runtime || localTtsStatus).slice(0, 120) : '—' }}
          </p>
        </div>
        <div class="flex flex-wrap gap-1.5">
          <DfButton
            size="xs"
            variant="outline"
            :loading="localTtsBusy"
            @click="async () => { localTtsBusy = true; try { const r = await configApi.ttsTest({}); toast.success(String(r.message || t('testSucceeded'))) } catch (e) { toast.error(errorMessage(e)) } finally { localTtsBusy = false } }"
          >
            {{ t('settingsTtsTest') }}
          </DfButton>
          <DfButton size="xs" variant="outline" :loading="localTtsBusy" @click="runLocalTtsOp('runtime')">{{ t('settingsLocalTtsRuntime') }}</DfButton>
          <DfButton size="xs" variant="primary" :loading="localTtsBusy" @click="runLocalTtsOp('model')">{{ t('settingsLocalTtsModel') }}</DfButton>
          <label class="inline-flex items-center gap-1 h-7 px-2.5 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface-2)] text-[11.5px] font-medium cursor-pointer hover:border-[var(--accent-border)]">
            <Upload class="h-3 w-3" />
            <span>{{ t('settingsLocalTtsArchive') }}</span>
            <input
              type="file"
              accept=".zip,.tar,.gz,.tgz"
              class="hidden"
              @change="uploadLocalTtsArchive"
            >
          </label>
          <DfButton size="xs" variant="danger" :loading="localTtsBusy" @click="runLocalTtsOp('uninstall')">{{ t('settingsLocalTtsUninstall') }}</DfButton>
        </div>
      </div>
    </section>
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

      <!-- Pure-Frontend Craft Controls (Icon Style / Ornaments / Effects) -->
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 border-t border-[var(--border-subtle)]">
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-2">
          <span class="block text-xs font-semibold text-[var(--text-secondary)]">{{ t('iconStyleLabel') }}</span>
          <div class="grid grid-cols-2 gap-1.5">
            <button type="button" class="h-7 rounded-lg text-xs cursor-pointer" :class="iconStyle === 'etched' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="setIconStyle('etched')">{{ t('iconEtched') }}</button>
            <button type="button" class="h-7 rounded-lg text-xs cursor-pointer" :class="iconStyle === 'painterly' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="setIconStyle('painterly')">{{ t('iconPainterly') }}</button>
          </div>
        </div>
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
      <div v-if="pluginThemes.length" class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
        <h3 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('settingsPluginThemesTitle') }}</h3>
        <div class="flex flex-wrap gap-2">
          <span
            v-for="(pt, idx) in pluginThemes"
            :key="idx"
            class="px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs text-[var(--text-primary)]"
          >
            {{ pt.name || pt.title || pt.id }}
          </span>
        </div>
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
              <DfButton v-if="customFlags[opt.id]" size="xs" variant="ghost" @click="resetBackgroundImage(opt.id)">{{ t('reset') }}</DfButton>
            </div>
          </div>
        </article>
      </div>
    </section>
  </div>
</template>
