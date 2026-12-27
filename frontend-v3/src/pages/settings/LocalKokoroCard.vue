<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RefreshCw, Upload, Volume2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfProgressBar from '@/components/ui/DfProgressBar.vue'
import CustomMirrorDisclosure from './CustomMirrorDisclosure.vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAudioPreview } from '@/composables/useAudioPreview'
import { useAppLocale } from '@/lib/i18n'
import { useInstallTaskStore } from '@/stores/useInstallTaskStore'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  onBeforeTest?: () => Promise<boolean>
  ttsRate?: number
  defaultVoice?: string
}>()

const { locale, t } = useAppLocale()
const { playBlob } = useAudioPreview()
const settingsStore = useSettingsStore()
const toast = useToastStore()
const installTasks = useInstallTaskStore()

type LocalModelInfo = {
  id?: string
  label?: string
  installed?: boolean
  ready?: boolean
  installed_bytes?: number
  approx_bytes?: number
  speakers?: number
  license?: string
  runtime_available?: boolean
  runtime_installable?: boolean
  runtime_detail?: string
  runtime_install_hint?: string
  runtime_error?: string
}

const modelInfo = ref<LocalModelInfo | null>(null)
const busy = ref<'load' | 'test' | 'archive' | 'uninstall' | ''>('')
const errorText = ref('')
const zipInput = ref<HTMLInputElement | null>(null)
const KOKORO_RUNTIME_KEY = 'kokoro-runtime'
const KOKORO_MODEL_KEY = 'kokoro-model'
const runtimeInstalling = computed(() => installTasks.isRunning(KOKORO_RUNTIME_KEY))
const modelInstalling = computed(() => installTasks.isRunning(KOKORO_MODEL_KEY))
const anyBusy = computed(() => Boolean(busy.value) || runtimeInstalling.value || modelInstalling.value)

const statusBadge = computed(() => {
  if (!modelInfo.value) return { label: '—', tone: 'muted' as const }
  if (modelInfo.value.ready) return { label: t('ttsLocalStatusReady'), tone: 'success' as const }
  if (modelInfo.value.installed) return { label: t('ttsLocalStatusNeedRuntime'), tone: 'warning' as const }
  return { label: t('embeddingModelStatusNotInstalled'), tone: 'muted' as const }
})

function formatBytes(n?: number): string {
  const bytes = Number(n || 0)
  if (bytes <= 0) return ''
  if (bytes >= 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024 / 1024).toFixed(1)} GB`
  if (bytes >= 1024 * 1024) return `${Math.round(bytes / 1024 / 1024)} MB`
  return `${Math.round(bytes / 1024)} KB`
}

async function refresh() {
  busy.value = 'load'
  errorText.value = ''
  try {
    const res = await configApi.ttsLocalStatus()
    modelInfo.value = (res.model || null) as LocalModelInfo | null
  } catch (err) {
    errorText.value = errorMessage(err)
  } finally {
    if (busy.value === 'load') busy.value = ''
  }
}

async function runOp(op: 'runtime' | 'model' | 'uninstall') {
  if (op === 'uninstall') {
    const ok = await toast.confirm({ title: t('delete'), content: t('ttsLocalUninstall'), danger: true })
    if (!ok || anyBusy.value) return
    busy.value = 'uninstall'
    errorText.value = ''
    try {
      await configApi.ttsLocalUninstallModel()
      toast.success(t('settingsSaved'))
      await refresh()
    } catch (err) {
      errorText.value = errorMessage(err)
      toast.error(errorText.value)
    } finally {
      busy.value = ''
    }
    return
  }
  if (op === 'runtime') {
    if (installTasks.isRunning(KOKORO_RUNTIME_KEY)) return
    errorText.value = ''
    try {
      await installTasks.start(KOKORO_RUNTIME_KEY, { kind: 'kokoro-runtime', id: 'runtime', label: t('ttsLocalRuntimeInstall') }, () => configApi.ttsLocalInstallRuntime())
      toast.success(t('settingsSaved'))
    } catch (err) {
      errorText.value = errorMessage(err)
      toast.error(errorText.value)
    }
    return
  }
  if (installTasks.isRunning(KOKORO_MODEL_KEY)) return
  errorText.value = ''
  try {
    const customMirror = String(settingsStore.config.kokoro_custom_mirror_url || '').trim()
    await installTasks.start(KOKORO_MODEL_KEY, { kind: 'kokoro-model', id: 'model', label: t('ttsLocalDownloadInstall') }, () => configApi.ttsLocalInstallModel(customMirror || undefined))
    toast.success(t('settingsSaved'))
  } catch (err) {
    errorText.value = errorMessage(err)
    toast.error(errorText.value)
  }
}

async function uploadArchive(ev: Event) {
  const input = ev.target as HTMLInputElement
  const f = input.files?.[0]
  input.value = ''
  if (!f) return
  busy.value = 'archive'
  errorText.value = ''
  try {
    const form = new FormData()
    form.append('file', f)
    await configApi.ttsLocalInstallArchive(form)
    toast.success(t('importSuccess'))
    await refresh()
  } catch (err) {
    errorText.value = errorMessage(err)
    toast.error(errorText.value)
  } finally {
    busy.value = ''
  }
}

async function testTts() {
  busy.value = 'test'
  try {
    if (props.onBeforeTest && !(await props.onBeforeTest())) return
    const res = await configApi.ttsTest({
      text: t('ttsTestText'),
      voice: props.defaultVoice || '',
      language: locale.value,
      speed: props.ttsRate || 1.0,
    })
    await playBlob(await res.blob(), props.ttsRate || 1.0)
    toast.success(t('testSucceeded'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = ''
  }
}

onMounted(() => { void refresh() })
watch(() => installTasks.completionTick, () => { if (!installTasks.hasRunning(['kokoro-runtime', 'kokoro-model'])) void refresh() })
</script>

<template>
  <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="space-y-0.5 min-w-0">
        <div class="flex items-center gap-2">
          <h3 class="text-sm font-semibold text-[var(--text-primary)]">
            {{ modelInfo?.label || t('ttsLocalKokoroTitle') }}
          </h3>
          <span
            class="px-2 py-0.5 rounded-full text-[11px] font-medium"
            :class="statusBadge.tone === 'success'
              ? 'bg-[var(--success-soft)] text-[var(--success)]'
              : statusBadge.tone === 'warning'
                ? 'bg-[var(--warning-soft)] text-[var(--warning)]'
                : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
          >
            {{ statusBadge.label }}
          </span>
        </div>
        <p v-if="modelInfo" class="flex flex-wrap gap-2.5 text-[11px] text-[var(--text-muted)]">
          <span v-if="formatBytes(modelInfo.installed_bytes || modelInfo.approx_bytes)">
            {{ t('ttsLocalKokoroSizeHint', { size: formatBytes(modelInfo.installed_bytes || modelInfo.approx_bytes) }) }}
          </span>
          <span v-if="modelInfo.speakers">
            {{ t('ttsLocalKokoroSpeakersHint', { count: modelInfo.speakers }) }}
          </span>
          <span v-if="modelInfo.license">{{ modelInfo.license }}</span>
        </p>
        <p class="text-[11.5px] text-[var(--text-muted)]">{{ t('ttsLocalKokoroHint') }}</p>
      </div>
      <DfButton size="xs" variant="ghost" :loading="busy === 'load'" :title="t('refresh')" :aria-label="t('refresh')" @click="refresh">
        <RefreshCw class="h-3.5 w-3.5" />
      </DfButton>
    </div>

    <CustomMirrorDisclosure v-model="settingsStore.config.kokoro_custom_mirror_url" />

    <div v-if="modelInfo && !modelInfo.runtime_available" class="rounded-lg border border-[var(--warning)]/35 bg-[var(--warning-soft)]/50 p-3 space-y-2 text-xs">
      <p class="text-[var(--text-secondary)]">
        {{ modelInfo.runtime_error || (modelInfo.runtime_installable === false ? modelInfo.runtime_detail : t('ttsLocalRuntimeHint')) }}
      </p>
      <div class="flex flex-wrap items-center gap-2">
        <DfButton
          size="xs"
          variant="primary"
          :loading="runtimeInstalling"
          :disabled="anyBusy || modelInfo.runtime_installable === false"
          @click="runOp('runtime')"
        >
          {{ t('ttsLocalRuntimeInstall') }}
        </DfButton>
        <code v-if="modelInfo.runtime_installable === false && modelInfo.runtime_install_hint" class="text-[11px] font-mono text-[var(--text-muted)]">
          {{ modelInfo.runtime_install_hint }}
        </code>
      </div>
    </div>

    <p v-if="errorText" class="text-xs text-[var(--danger)]">{{ errorText }}</p>

    <div class="flex flex-wrap items-center gap-2">
      <DfButton size="xs" variant="outline" :loading="busy === 'test'" :disabled="anyBusy" @click="testTts">
        <Volume2 class="h-3.5 w-3.5" />
        <span>{{ t('settingsTtsTest') }}</span>
      </DfButton>
      <DfButton size="xs" variant="primary" :loading="modelInstalling" :disabled="anyBusy" @click="runOp('model')">
        {{ modelInfo?.installed ? t('ttsLocalReinstall') : t('ttsLocalDownloadInstall') }}
      </DfButton>
      <input ref="zipInput" type="file" accept=".zip,application/zip" class="hidden" @change="uploadArchive" />
      <DfButton size="xs" variant="outline" :loading="busy === 'archive'" :disabled="anyBusy" @click="zipInput?.click()">
        <Upload class="h-3.5 w-3.5" />
        <span>{{ t('ttsLocalInstallArchive') }}</span>
      </DfButton>
      <DfButton v-if="modelInfo?.installed" size="xs" variant="danger" :loading="busy === 'uninstall'" :disabled="anyBusy" @click="runOp('uninstall')">
        {{ t('ttsLocalUninstall') }}
      </DfButton>
    </div>

    <div v-if="runtimeInstalling" class="space-y-1">
      <span class="text-[11px] font-medium text-[var(--accent-strong)]">{{ t('ttsLocalRuntimeInstalling') }}</span>
      <DfProgressBar :label="t('ttsLocalRuntimeInstalling')" />
    </div>
    <div v-if="modelInstalling" class="space-y-1">
      <span class="text-[11px] font-medium text-[var(--accent-strong)]">{{ t('ttsLocalModelDownloading') }}</span>
      <DfProgressBar :label="t('ttsLocalModelDownloading')" />
    </div>
  </section>
</template>
