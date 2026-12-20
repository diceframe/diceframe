<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RefreshCw, Upload, Volume2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { configApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  onBeforeTest?: () => Promise<boolean>
  ttsRate?: number
  defaultVoice?: string
}>()

const { locale, t } = useAppLocale()
const settingsStore = useSettingsStore()
const toast = useToastStore()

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
}

const modelInfo = ref<LocalModelInfo | null>(null)
const busy = ref<'load' | 'test' | 'runtime' | 'model' | 'archive' | 'uninstall' | ''>('')
const errorText = ref('')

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
    if (!ok) return
  }
  busy.value = op
  errorText.value = ''
  try {
    if (op === 'runtime') await configApi.ttsLocalInstallRuntime()
    else if (op === 'model') {
      const customMirror = String(settingsStore.config.kokoro_custom_mirror_url || '').trim()
      await configApi.ttsLocalInstallModel(customMirror || undefined)
    }
    else await configApi.ttsLocalUninstallModel()
    toast.success(t('settingsSaved'))
    await refresh()
  } catch (err) {
    errorText.value = errorMessage(err)
    toast.error(errorText.value)
  } finally {
    busy.value = ''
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
  let url = ''
  try {
    if (props.onBeforeTest && !(await props.onBeforeTest())) return
    const res = await configApi.ttsTest({
      text: t('ttsTestText'),
      voice: props.defaultVoice || '',
      language: locale.value,
      speed: props.ttsRate || 1.0,
    })
    const blob = await res.blob()
    url = URL.createObjectURL(blob)
    const audio = new Audio(url)
    audio.playbackRate = props.ttsRate || 1.0
    const cleanup = () => { if (url) { URL.revokeObjectURL(url); url = '' } }
    audio.onended = cleanup
    audio.onerror = cleanup
    await audio.play()
    toast.success(t('testSucceeded'))
  } catch (err) {
    if (url) URL.revokeObjectURL(url)
    toast.error(errorMessage(err))
  } finally {
    busy.value = ''
  }
}

onMounted(() => { void refresh() })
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
      <DfButton size="xs" variant="ghost" :loading="busy === 'load'" @click="refresh">
        <RefreshCw class="h-3.5 w-3.5" />
      </DfButton>
    </div>

    <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-2.5 space-y-1.5">
      <label class="block space-y-1 text-xs">
        <span class="font-medium text-[var(--text-secondary)]">{{ t('customModelMirrorLabel') }}</span>
        <DfInput
          v-model="settingsStore.config.kokoro_custom_mirror_url"
          type="url"
          :placeholder="t('customModelMirrorPlaceholder')"
        />
      </label>
      <p class="text-[11px] leading-relaxed text-[var(--warning)]">
        {{ t('customModelMirrorWarning') }}
      </p>
    </div>

    <div v-if="modelInfo && !modelInfo.runtime_available" class="rounded-lg border border-[var(--warning)]/35 bg-[var(--warning-soft)]/50 p-3 space-y-2 text-xs">
      <p class="text-[var(--text-secondary)]">
        {{ modelInfo.runtime_installable === false ? modelInfo.runtime_detail : t('ttsLocalRuntimeHint') }}
      </p>
      <div class="flex flex-wrap items-center gap-2">
        <DfButton
          size="xs"
          variant="primary"
          :loading="busy === 'runtime'"
          :disabled="Boolean(busy) || modelInfo.runtime_installable === false"
          @click="runOp('runtime')"
        >
          {{ t('ttsLocalRuntimeInstall') }}
        </DfButton>
        <code v-if="modelInfo.runtime_install_hint" class="text-[11px] font-mono text-[var(--text-muted)]">
          {{ modelInfo.runtime_install_hint }}
        </code>
      </div>
    </div>

    <p v-if="errorText" class="text-xs text-[var(--danger)]">{{ errorText }}</p>

    <div class="flex flex-wrap gap-1.5">
      <DfButton size="xs" variant="outline" :loading="busy === 'test'" :disabled="Boolean(busy)" @click="testTts">
        <Volume2 class="h-3.5 w-3.5" />
        <span>{{ t('settingsTtsTest') }}</span>
      </DfButton>
      <DfButton size="xs" variant="primary" :loading="busy === 'model'" :disabled="Boolean(busy)" @click="runOp('model')">
        {{ modelInfo?.installed ? t('ttsLocalReinstall') : t('ttsLocalDownloadInstall') }}
      </DfButton>
      <label class="inline-flex items-center gap-1 h-7 px-2.5 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface-2)] text-[11.5px] font-medium cursor-pointer hover:border-[var(--accent-border)]">
        <Upload class="h-3 w-3" />
        <span>{{ t('ttsLocalInstallArchive') }}</span>
        <input type="file" accept=".zip,application/zip" class="hidden" @change="uploadArchive" />
      </label>
      <DfButton v-if="modelInfo?.installed" size="xs" variant="danger" :loading="busy === 'uninstall'" :disabled="Boolean(busy)" @click="runOp('uninstall')">
        {{ t('ttsLocalUninstall') }}
      </DfButton>
    </div>
  </section>
</template>
