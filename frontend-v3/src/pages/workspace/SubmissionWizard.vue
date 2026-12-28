<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { CheckCircle2, Copy, Cpu, ExternalLink, Package, ShieldCheck, XCircle } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import type { SuitePackagePlan } from '@/features/creator/blueprintNav'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { contentPackSubmissionUrl } from '@/lib/contentPackSubmission'
import { CONTENT_PACK_ID_PATTERN, parseGithubRepository } from './creatorTemplates'

const props = defineProps<{
  pluginId: string
  pluginName?: string
  description?: string
  version: string
  fileName: string
  suite?: SuitePackagePlan
}>()

const { t } = useAppLocale()

const STORAGE_KEY = 'diceframe:submission-repository-url'
const repoUrl = ref(readStored())
const copied = ref(false)

function readStored(): string {
  try {
    return localStorage.getItem(STORAGE_KEY) || ''
  } catch {
    return ''
  }
}

watch(repoUrl, (val) => {
  try {
    if (val.trim()) localStorage.setItem(STORAGE_KEY, val.trim())
    else localStorage.removeItem(STORAGE_KEY)
  } catch { /* ignore */ }
})

const repository = computed(() => parseGithubRepository(repoUrl.value))
const newRepoUrl = computed(() => `https://github.com/new?name=${encodeURIComponent(props.pluginId)}`)
const uploadUrl = computed(() =>
  repository.value ? `https://github.com/${repository.value.owner}/${repository.value.repo}/upload/main` : '',
)
const releaseUrl = computed(() =>
  repository.value
    ? `https://github.com/${repository.value.owner}/${repository.value.repo}/releases/new?tag=${encodeURIComponent(`v${props.version}`)}`
    : '',
)
const submitUrl = computed(() => contentPackSubmissionUrl(props.pluginId, repoUrl.value))
const isDfplugin = computed(() => props.fileName.toLowerCase().endsWith('.dfplugin'))

const preflightChecks = computed(() => [
  { id: 'id', ok: CONTENT_PACK_ID_PATTERN.test(props.pluginId.trim()), label: t('submitPreflightId') },
  { id: 'version', ok: /^\d+\.\d+\.\d+/.test(props.version.trim()), label: t('submitPreflightVersion') },
  { id: 'desc', ok: Boolean((props.description || '').trim().length >= 6), label: t('submitPreflightDesc') },
])

const steps = computed(() => [
  {
    id: 'prepare',
    title: t('submitWizardStepFile'),
    hint: isDfplugin.value
      ? t('submitWizardStepFileHintDfplugin', { file: props.fileName })
      : t('submitWizardStepFileHint', { file: props.fileName }),
    action: null as { label: string; href: string } | null,
    ready: true,
  },
  {
    id: 'repository',
    title: t('submitWizardStepRepo'),
    hint: t('submitWizardStepRepoHint', { id: props.pluginId }),
    action: { label: t('submitWizardOpen'), href: newRepoUrl.value },
    ready: true,
  },
  {
    id: 'upload',
    title: t('submitWizardStepUpload'),
    hint: t('submitWizardStepUploadHint'),
    action: uploadUrl.value ? { label: t('submitWizardOpen'), href: uploadUrl.value } : null,
    ready: Boolean(repository.value),
  },
  {
    id: 'release',
    title: t('submitWizardStepRelease'),
    hint: t('submitWizardStepReleaseHint', { version: `v${props.version}` }),
    action: releaseUrl.value ? { label: t('submitWizardOpen'), href: releaseUrl.value } : null,
    ready: Boolean(repository.value),
  },
  {
    id: 'submit',
    title: t('submitWizardStepSubmit'),
    hint: t('submitWizardStepSubmitHint'),
    action: { label: t('submitWizardSubmit'), href: submitUrl.value },
    ready: Boolean(repository.value),
  },
])

let copiedTimer: number | null = null

async function copyNewRepoUrl() {
  if (await copyToClipboard(newRepoUrl.value)) {
    copied.value = true
    if (copiedTimer !== null) window.clearTimeout(copiedTimer)
    copiedTimer = window.setTimeout(() => {
      copied.value = false
      copiedTimer = null
    }, 1600)
  }
}

onBeforeUnmount(() => {
  if (copiedTimer !== null) {
    window.clearTimeout(copiedTimer)
    copiedTimer = null
  }
})
</script>

<template>
  <div class="space-y-4 text-xs">
    <!-- Live Store Preview Card + Suite Packaging Notice -->
    <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3.5 space-y-2.5">
      <div class="flex items-start justify-between gap-3">
        <div class="min-w-0 space-y-1">
          <div class="flex items-center gap-2">
            <Package class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
            <strong class="text-sm text-[var(--text-primary)] truncate">{{ pluginName || pluginId }}</strong>
            <span class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[10px] font-mono text-[var(--accent-strong)]">v{{ version }}</span>
          </div>
          <p class="text-[11px] text-[var(--text-secondary)] line-clamp-2">{{ description || t('creatorOverviewNoDescHint') }}</p>
        </div>
        <span class="font-mono text-[10.5px] text-[var(--text-muted)] shrink-0">{{ pluginId }}</span>
      </div>

      <!-- Pre-flight Checks -->
      <div class="flex flex-wrap gap-2 pt-2 border-t border-[var(--border-subtle)]">
        <span
          v-for="chk in preflightChecks"
          :key="chk.id"
          class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10.5px]"
          :class="chk.ok ? 'bg-[var(--success-soft)] text-[var(--success)]' : 'bg-[var(--warning-soft)] text-[var(--warning)]'"
        >
          <CheckCircle2 v-if="chk.ok" class="h-3 w-3" />
          <XCircle v-else class="h-3 w-3" />
          <span>{{ chk.label }}</span>
        </span>
      </div>

      <!-- Suite Packaging Advice -->
      <div
        v-if="suite"
        class="rounded-xl border px-3 py-2 flex items-start gap-2 text-[11px]"
        :class="suite.mode === 'composite_suite'
          ? 'border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)]/50 text-[var(--text-primary)]'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
      >
        <Cpu v-if="suite.mode === 'composite_suite'" class="h-4 w-4 text-[var(--warning)] shrink-0 mt-0.5" />
        <ShieldCheck v-else class="h-4 w-4 text-[var(--success)] shrink-0 mt-0.5" />
        <p class="leading-relaxed">
          {{ suite.mode === 'composite_suite'
            ? t('creatorSuiteCompositeDesc')
            : suite.mode === 'single_runtime_plugin'
              ? t('creatorSuiteRuntimeDesc')
              : t('creatorSuiteSinglePackDesc') }}
        </p>
      </div>
    </section>

    <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('submitWizardIntro') }}</p>

    <div class="space-y-1">
      <label class="font-medium text-[var(--text-secondary)]">{{ t('submitWizardRepoLabel') }}</label>
      <DfInput v-model="repoUrl" placeholder="https://github.com/you/your-pack" />
      <p class="text-[11px] text-[var(--text-muted)]">
        {{ repository ? t('submitWizardRepoDetected', { owner: repository.owner, repo: repository.repo }) : t('submitWizardRepoHint') }}
      </p>
    </div>

    <ol class="space-y-2">
      <li
        v-for="(step, idx) in steps"
        :key="step.id"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 flex items-start gap-2.5"
        :class="step.ready ? '' : 'opacity-60'"
      >
        <span class="h-6 w-6 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] font-bold grid place-items-center shrink-0">
          {{ idx + 1 }}
        </span>
        <div class="min-w-0 flex-1 space-y-1">
          <strong class="block text-[var(--text-primary)]">{{ step.title }}</strong>
          <p class="text-[var(--text-secondary)] leading-relaxed">{{ step.hint }}</p>
          <p v-if="!step.ready" class="text-[11px] text-[var(--text-muted)]">{{ t('submitWizardNeedsRepo') }}</p>
          <a
            v-else-if="step.action"
            :href="step.action.href"
            target="_blank"
            rel="noopener"
            class="inline-flex items-center gap-1 text-[var(--accent-strong)] font-semibold hover:underline"
          >
            <span>{{ step.action.label }}</span>
            <ExternalLink class="h-3 w-3" />
          </a>
        </div>
      </li>
    </ol>

    <div class="flex flex-wrap items-center gap-2 pt-1">
      <DfButton size="xs" variant="outline" @click="copyNewRepoUrl">
        <Copy class="h-3 w-3" />
        <span>{{ copied ? t('submitWizardCopied') : t('submitWizardCopyRepo') }}</span>
      </DfButton>
      <span class="text-[11px] text-[var(--text-muted)]">{{ t('submitWizardCopyHint') }}</span>
    </div>
  </div>
</template>
