<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Copy, ExternalLink } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { contentPackSubmissionUrl, parseGithubRepository } from './creatorTemplates'

const props = defineProps<{
  pluginId: string
  version: string
  fileName: string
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

async function copyNewRepoUrl() {
  if (await copyToClipboard(newRepoUrl.value)) {
    copied.value = true
    window.setTimeout(() => { copied.value = false }, 1600)
  }
}
</script>

<template>
  <div class="space-y-3 text-xs">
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
