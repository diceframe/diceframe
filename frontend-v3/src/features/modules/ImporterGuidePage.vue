<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  AlertTriangle, CheckCircle2, Copy, Download, FileJson, Loader2,
  Layers, PackageCheck, RefreshCw, ShieldCheck, Sparkles, Upload,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfTabs from '@/components/ui/DfTabs.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import { errorMessage } from '@/api/client'
import { copyToClipboard, downloadResponse } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useModuleEnable } from './useModuleEnable'
import ImportWorkbenchPanel from './ImportWorkbenchPanel.vue'
import { useToastStore } from '@/stores/useToastStore'
import { importerApi, modulesFeatureApi, type ImporterJob } from './api'

const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()
const enableModule = useModuleEnable()

const pageMode = ref<'wizard' | 'workbench'>('wizard')
const modeTabs = computed(() => [
  { id: 'wizard', label: t('importWorkbenchModeWizard'), icon: FileJson },
  { id: 'workbench', label: t('importWorkbenchModeWorkbench'), icon: Layers },
])
const skillBusy = ref(false)
const promptCopied = ref(false)
const planFile = ref<File | null>(null)
const submitting = ref(false)
const job = ref<ImporterJob | null>(null)
const installFile = ref<File | null>(null)
const preview = ref<{ blockers: string[]; warnings: string[] } | null>(null)
const installBusy = ref(false)
const installed = ref(false)
let pollTimer: ReturnType<typeof setInterval> | null = null

const report = computed(() => job.value?.report || null)
const doctor = computed(() => report.value?.doctor || {})
const smoke = computed(() => doctor.value.smoke || {})
const counts = computed(() => {
  const value = report.value?.counts || {}
  return [
    { key: 'nodes', label: t('importerGuideCountNodes'), value: Number(value.nodes || 0) },
    { key: 'encounters', label: t('importerGuideCountEncounters'), value: Number(value.encounters || 0) },
    { key: 'monsters', label: t('importerGuideCountMonsters'), value: Number(value.monsters || 0) },
    { key: 'npcs', label: t('importerGuideCountNpcs'), value: Number(value.npcs || 0) },
    { key: 'book_entries', label: t('importerGuideCountBook'), value: Number(value.book_entries || 0) },
  ]
})
const stageText = computed(() => {
  switch (job.value?.stage) {
    case 'queued': return t('importerGuideStageQueued')
    case 'validating': return t('importerGuideStageValidating')
    case 'building': return t('importerGuideStageBuilding')
    case 'doctor': return t('importerGuideStageDoctor')
    case 'packaging': return t('importerGuideStagePackaging')
    default: return t('importerGuideRunning')
  }
})
const reportTitle = computed(() => String(report.value?.module?.title || ''))
const reportVersion = computed(() => String(report.value?.module?.version || job.value?.package?.version || ''))
const limitations = computed(() => Array.isArray(report.value?.known_limitations) ? report.value?.known_limitations || [] : [])
const canConfirmInstall = computed(() => Boolean(preview.value && !preview.value.blockers.length && !installBusy.value))

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function terminalStatus(status: string): boolean {
  return status === 'needs_fix' || status === 'succeeded' || status === 'failed'
}

function startPolling(jobId: string) {
  stopPolling()
  const tick = async () => {
    try {
      const res = await importerApi.job(jobId)
      job.value = res.job
      if (terminalStatus(res.job.status)) stopPolling()
    } catch (err) {
      stopPolling()
      toast.error(errorMessage(err))
    }
  }
  pollTimer = setInterval(() => { void tick() }, 1000)
  void tick()
}

async function downloadSkill() {
  if (skillBusy.value) return
  skillBusy.value = true
  try {
    const res = await importerApi.downloadSkill()
    await downloadResponse(res, 'df-import-skill.zip')
    toast.success(t('importerGuideSkillDownloaded'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    skillBusy.value = false
  }
}

async function copyPrompt() {
  const ok = await copyToClipboard(t('importerGuidePrompt'))
  if (!ok) {
    toast.error(t('importerGuideCopyFailed'))
    return
  }
  promptCopied.value = true
  toast.success(t('copied'))
  window.setTimeout(() => { promptCopied.value = false }, 2000)
}

function onPickPlan(file: File | null) {
  planFile.value = file
  job.value = null
  preview.value = null
  installFile.value = null
  installed.value = false
  stopPolling()
}

async function submitPlan() {
  if (!planFile.value || submitting.value) return
  submitting.value = true
  stopPolling()
  job.value = null
  preview.value = null
  installFile.value = null
  installed.value = false
  try {
    const form = new FormData()
    form.append('plan', planFile.value)
    const res = await importerApi.submitPlan(form)
    job.value = res.job
    startPolling(res.job.job_id)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}

async function copyIssues() {
  if (!job.value) return
  const ok = await copyToClipboard(JSON.stringify(job.value.issues || [], null, 2))
  if (ok) toast.success(t('copied'))
  else toast.error(t('importerGuideCopyFailed'))
}

async function downloadPackage() {
  if (!job.value?.package) return
  try {
    const res = await importerApi.packageBlob(job.value.job_id)
    await downloadResponse(res, job.value.package.filename)
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function loadInstallFile(): Promise<File | null> {
  if (installFile.value) return installFile.value
  if (!job.value?.package) return null
  const res = await importerApi.packageBlob(job.value.job_id)
  const blob = await res.blob()
  installFile.value = new File([blob], job.value.package.filename, { type: blob.type || 'application/zip' })
  return installFile.value
}

async function previewInstall() {
  if (!job.value?.package || installBusy.value) return
  installBusy.value = true
  try {
    const file = await loadInstallFile()
    if (!file) return
    const form = new FormData()
    form.append('file', file)
    const res = await modulesFeatureApi.previewImport(form)
    preview.value = { blockers: res.blockers || [], warnings: res.warnings || [] }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    installBusy.value = false
  }
}

async function confirmInstall() {
  if (!job.value?.package || !installFile.value || !canConfirmInstall.value) return
  installBusy.value = true
  try {
    const form = new FormData()
    form.append('file', installFile.value)
    const res = await modulesFeatureApi.importPackage(form)
    preview.value = null
    if (res.id && res.enabled === false) {
      const enableNow = await toast.confirm({
        title: res.name || res.id,
        content: t('modInstallEnablePrompt', { name: res.name || res.id }),
      })
      if (enableNow) await enableModule(res.id)
    }
    installed.value = true
    toast.success(t('importSuccess'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    installBusy.value = false
  }
}

function goModulesImport() {
  void router.push({ path: '/modules', query: { import: '1' } })
}

function goModules() {
  void router.push('/modules')
}

function goCreatorStudio() {
  void router.push('/creator')
}

function goExternalAiSettings() {
  void router.push({ path: '/settings', query: { section: 'external_ai' } })
}

onBeforeUnmount(stopPolling)
</script>

<template>
  <DfPageShell eyebrow="MODULE IMPORT" :title="t('importerGuideTitle')" :subtitle="t('importerGuideSubtitle')">
    <template #actions>
      <div class="flex flex-wrap items-center gap-2">
        <DfButton size="sm" variant="outline" data-testid="importer-open-creator" @click="goCreatorStudio">
          <Sparkles class="h-4 w-4" />
          <span>{{ t('importerGuideCreatorStudio') }}</span>
        </DfButton>
        <DfButton size="sm" variant="outline" @click="goModules">
          <PackageCheck class="h-4 w-4" />
          <span>{{ t('importerGuideBackToModules') }}</span>
        </DfButton>
      </div>
    </template>

    <div
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-4 py-2.5 text-[11.5px] text-[var(--text-secondary)] flex flex-wrap items-center gap-x-4 gap-y-1"
      data-testid="importer-lifecycle-legend"
    >
      <strong class="text-[var(--text-primary)]">{{ t('importerGuideModeLegend') }}</strong>
      <span>{{ t('importerGuideLegendDraft') }}</span>
      <span>{{ t('importerGuideLegendPlaytest') }}</span>
    </div>

    <DfTabs v-model="pageMode" :items="modeTabs" size="sm" />

    <!-- Step 1: applicability & privacy -->
    <section v-if="pageMode === 'wizard'" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3 text-xs">
      <h2 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('importerGuideStep1Title') }}</h2>
      <ul class="space-y-1.5 pl-5 list-disc text-[var(--text-secondary)]">
        <li>{{ t('importerGuideSupport1') }}</li>
        <li>{{ t('importerGuideSupport2') }}</li>
        <li>{{ t('importerGuideSupport3') }}</li>
      </ul>
      <p class="rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] px-3 py-2 text-[var(--warning)]">
        {{ t('importerGuideUnsupported') }}
      </p>
      <div class="flex flex-wrap gap-x-5 gap-y-1.5 text-[var(--text-secondary)]">
        <span class="inline-flex items-start gap-1.5"><ShieldCheck class="h-3.5 w-3.5 mt-0.5 shrink-0" />{{ t('importerGuidePrivacy') }}</span>
      </div>
      <p class="text-[var(--text-muted)]">{{ t('importerGuideDifference') }}</p>
    </section>

    <!-- Step 2: hand to external AI agent -->
    <section v-if="pageMode === 'wizard'" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3 text-xs">
      <h2 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('importerGuideStep2Title') }}</h2>
      <p class="text-[var(--text-secondary)]">{{ t('importerGuideStep2Desc') }}</p>
      <div class="flex flex-wrap items-center gap-2.5">
        <DfButton size="sm" variant="primary" :loading="skillBusy" @click="downloadSkill">
          <Download class="h-3.5 w-3.5" />
          <span>{{ t('importerGuideDownloadSkill') }}</span>
        </DfButton>
        <DfButton size="sm" variant="outline" @click="copyPrompt">
          <Copy class="h-3.5 w-3.5" />
          <span>{{ promptCopied ? t('importerGuideCopied') : t('importerGuideCopyPrompt') }}</span>
        </DfButton>
        <span class="text-[var(--text-muted)]">{{ t('importerGuideSkillHint') }}</span>
      </div>
      <div class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3.5 py-2.5 text-[var(--text-secondary)]">
        <span>{{ t('importerGuideExternalAiHint') }}</span>
        <DfButton size="xs" variant="ghost" @click="goExternalAiSettings">
          <Sparkles class="h-3.5 w-3.5" />
          <span>{{ t('importerGuideExternalAiAction') }}</span>
        </DfButton>
      </div>
    </section>

    <!-- Step 3: upload plan.json and follow job -->
    <section v-if="pageMode === 'wizard'" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-3 text-xs">
      <h2 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('importerGuideStep3Title') }}</h2>
      <p class="text-[var(--text-secondary)]">{{ t('importerGuideStep3Desc') }}</p>
      <DfFilePicker :file="planFile" accept=".json,.zip,application/json,application/zip" @update:file="onPickPlan" />
      <div class="flex flex-wrap items-center gap-2.5">
        <DfButton size="sm" variant="primary" :loading="submitting" :disabled="!planFile || Boolean(job && !terminalStatus(job.status))" @click="submitPlan">
          <FileJson class="h-3.5 w-3.5" />
          <span>{{ t('importerGuideSubmit') }}</span>
        </DfButton>
      </div>

      <!-- running -->
      <div v-if="job && !terminalStatus(job.status)" class="flex items-center gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2.5 text-[var(--text-secondary)]">
        <Loader2 class="h-4 w-4 animate-spin text-[var(--accent-strong)] shrink-0" />
        <span>{{ stageText }}</span>
      </div>

      <!-- needs_fix -->
      <div v-else-if="job?.status === 'needs_fix'" class="space-y-2.5 rounded-xl border border-[var(--warning)]/45 bg-[var(--warning-soft)] p-4 text-[var(--warning)]">
        <div class="flex items-start gap-2">
          <AlertTriangle class="h-4 w-4 mt-0.5 shrink-0" />
          <div class="space-y-1">
            <strong class="block text-[var(--text-primary)]">{{ t('importerGuideNeedsFixTitle') }}</strong>
            <p>{{ t('importerGuideNeedsFixDesc', { blockers: job.blockers, warnings: job.warnings }) }}</p>
            <p v-if="job.codes.length" class="font-mono text-[10.5px] opacity-80">{{ job.codes.join(' · ') }}</p>
          </div>
        </div>
        <DfButton size="sm" variant="outline" @click="copyIssues">
          <Copy class="h-3.5 w-3.5" />
          <span>{{ t('importerGuideCopyIssues') }}</span>
        </DfButton>
      </div>

      <!-- failed -->
      <div v-else-if="job?.status === 'failed'" class="rounded-xl border border-[var(--danger)]/45 bg-[var(--danger-soft)] p-4 text-[var(--danger)] space-y-1">
        <strong class="flex items-center gap-1.5 text-[var(--text-primary)]"><AlertTriangle class="h-4 w-4" />{{ t('importerGuideErrorTitle') }}</strong>
        <p>{{ t('importerGuideErrorDesc') }}</p>
        <p v-if="job.error_code" class="font-mono text-[10.5px] opacity-80">{{ job.error_code }}</p>
      </div>

      <!-- succeeded -->
      <div v-else-if="job?.status === 'succeeded'" class="space-y-4 rounded-xl border border-[var(--success)]/45 bg-[var(--success-soft)]/50 p-4">
        <div class="flex items-start gap-2 text-[var(--text-primary)]">
          <CheckCircle2 class="h-4 w-4 mt-0.5 text-[var(--success)] shrink-0" />
          <div class="space-y-1">
            <strong class="block text-sm">{{ t('importerGuideSuccessTitle') }}</strong>
            <p class="text-[var(--text-secondary)]">{{ t('importerGuideSuccessDesc', { title: reportTitle, version: reportVersion }) }}</p>
          </div>
        </div>

        <div class="grid grid-cols-2 sm:grid-cols-5 gap-2">
          <div v-for="item in counts" :key="item.key" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2">
            <div class="text-[10.5px] text-[var(--text-muted)]">{{ item.label }}</div>
            <div class="text-base font-semibold font-mono text-[var(--text-primary)]">{{ item.value }}</div>
          </div>
        </div>

        <div class="space-y-1 text-[var(--text-secondary)]">
          <p v-if="Number(doctor.warnings || 0) > 0" class="text-[var(--warning)]">
            {{ t('importerGuideWarnings', { count: Number(doctor.warnings || 0) }) }}
          </p>
          <p>{{ t('importerGuideCombat', { settled: Number(smoke.combat_settled || 0), total: Number(smoke.combat_encounters || 0) }) }}</p>
          <div v-if="limitations.length">
            <strong class="text-[var(--text-primary)]">{{ t('importerGuideKnownLimitations') }}</strong>
            <ul class="mt-1 pl-5 list-disc space-y-0.5">
              <li v-for="(item, index) in limitations" :key="index">{{ item }}</li>
            </ul>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-2.5">
          <DfButton size="sm" variant="outline" @click="downloadPackage">
            <Download class="h-3.5 w-3.5" />
            <span>{{ t('importerGuideDownloadPackage') }}</span>
          </DfButton>
          <DfButton size="sm" variant="primary" :loading="installBusy" :disabled="installed" @click="previewInstall">
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('importerGuideInstall') }}</span>
          </DfButton>
        </div>

        <!-- import preview -->
        <div v-if="preview" class="space-y-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3">
          <strong class="text-[var(--text-primary)]">{{ t('modImportPreviewTitle') }}</strong>
          <div v-if="preview.blockers.length" class="rounded-xl border border-[var(--danger)]/45 bg-[var(--danger-soft)] p-2.5 text-[var(--danger)] space-y-1">
            <strong>{{ t('modImportBlockers') }}</strong>
            <div v-for="(item, index) in preview.blockers" :key="index">• {{ item }}</div>
          </div>
          <div v-if="preview.warnings.length" class="rounded-xl border border-[var(--warning)]/45 bg-[var(--warning-soft)] p-2.5 text-[var(--warning)] space-y-1">
            <div v-for="(item, index) in preview.warnings" :key="index">• {{ item }}</div>
          </div>
          <DfButton v-if="!preview.blockers.length" size="sm" variant="primary" :loading="installBusy" :disabled="!canConfirmInstall" @click="confirmInstall">
            <PackageCheck class="h-3.5 w-3.5" />
            <span>{{ t('importerGuideInstallConfirm') }}</span>
          </DfButton>
        </div>

        <div v-if="installed" class="space-y-2 rounded-xl border border-[var(--success)]/45 bg-[var(--bg-surface-1)] p-3">
          <p class="flex items-center gap-1.5 text-[var(--success)] font-semibold">
            <CheckCircle2 class="h-4 w-4" />{{ t('importerGuideInstalled') }}
          </p>
          <p class="text-[var(--text-secondary)]">{{ t('importerGuideStartHint') }}</p>
          <div class="flex flex-wrap gap-2">
            <DfButton size="sm" variant="outline" @click="goModules">{{ t('importerGuideGoModules') }}</DfButton>
            <DfButton size="sm" variant="outline" @click="goModulesImport">
              <Upload class="h-3.5 w-3.5" />
              <span>{{ t('importerGuideGoLocalImport') }}</span>
            </DfButton>
          </div>
        </div>

        <DfButton v-if="!preview && !installed" size="xs" variant="ghost" @click="job = null">
          <RefreshCw class="h-3 w-3" />
          <span>{{ t('importerGuideRetry') }}</span>
        </DfButton>
      </div>
    </section>

    <ImportWorkbenchPanel v-else />
  </DfPageShell>
</template>
