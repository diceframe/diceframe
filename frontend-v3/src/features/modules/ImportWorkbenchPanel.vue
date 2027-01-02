<script setup lang="ts">
import { computed, onMounted, provide, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  AlertTriangle, CheckCircle2, Download, Layers, PackageCheck, PlayCircle, RefreshCw,
} from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTabs, { type DfTabItem } from '@/components/ui/DfTabs.vue'
import { errorMessage } from '@/api/client'
import { downloadResponse } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useImportWorkbench } from '@/composables/useImportWorkbench'
import { useWorkbenchSourceAuthoring } from '@/composables/useWorkbenchSourceAuthoring'
import { useToastStore } from '@/stores/useToastStore'
import WorkbenchDraftList from './WorkbenchDraftList.vue'
import WorkbenchSectionForm from './WorkbenchSectionForm.vue'
import WorkbenchSourceAuthoringPanel from './WorkbenchSourceAuthoringPanel.vue'
import { SOURCE_AUTHORING_KEY } from './sourceAuthoringContext'
import { workbenchApi, type WorkbenchPatchOp } from './api'
import { shortDigest, statusBadgeVariant, statusLabelKey } from './workbenchFieldModel'

const props = withDefaults(defineProps<{
  pollIntervalMs?: number
}>(), {
  pollIntervalMs: 1000,
})

const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()
const workbench = useImportWorkbench(props.pollIntervalMs)
const {
  profiles, drafts, activeDraft, initialLoading, loaded, initialError,
  creating, patching, startingReview, installing, isReviewing,
} = workbench

const activeSectionId = ref('')
const runSmoke = ref(false)
const overwrite = ref(false)
const downloading = ref(false)

const descriptor = computed(() => {
  const current = activeDraft.value
  if (!current) return null
  return profiles.value.find(item => item.runtime === current.runtime && item.profile === current.profile) || null
})

const sectionTabs = computed<DfTabItem[]>(() => {
  const sections = descriptor.value?.sections || []
  if (!sections.length) return [{ id: '__all__', label: t('importWorkbenchSectionGeneral'), icon: Layers }]
  return sections.map(section => ({ id: section.section_id, label: section.title || section.section_id, icon: Layers }))
})

watch(sectionTabs, (tabs) => {
  if (!tabs.some(tab => tab.id === activeSectionId.value)) {
    activeSectionId.value = tabs[0]?.id || ''
  }
}, { immediate: true })

const activeSectionFields = computed(() => {
  const sections = descriptor.value?.sections || []
  return sections.find(section => section.section_id === activeSectionId.value)?.fields || []
})

const authoring = useWorkbenchSourceAuthoring(
  activeDraft,
  (draft) => {
    activeDraft.value = draft
    void workbench.refreshDrafts()
  },
  async (draftId) => {
    await workbench.selectDraft(draftId)
  },
)
provide(SOURCE_AUTHORING_KEY, authoring)

const sourceDescriptor = computed(() => descriptor.value?.source_authoring || null)

const activePlan = computed<Record<string, unknown>>(() => activeDraft.value?.plan || {})

const draftTitle = computed(() => {
  const planModule = activePlan.value.module
  if (planModule && typeof planModule === 'object' && !Array.isArray(planModule)) {
    const name = (planModule as Record<string, unknown>).name
    if (typeof name === 'string' && name.trim()) return name
  }
  return activeDraft.value?.package?.plugin_id || activeDraft.value?.draft_id.slice(0, 8) || ''
})

const canActOnDraft = computed(() => Boolean(activeDraft.value) && !isReviewing.value)
const canInstall = computed(() =>
  Boolean(activeDraft.value?.status === 'ready' && activeDraft.value?.package && !installing.value),
)
const canDownload = computed(() =>
  Boolean(activeDraft.value?.status === 'ready' && activeDraft.value?.package && !downloading.value),
)
const visibleIssues = computed(() => (activeDraft.value?.issues || []).slice(0, 30))
const reportSummary = computed(() => activeDraft.value?.report || null)

onMounted(() => {
  void workbench.loadInitial()
})

async function onSaveSection(ops: WorkbenchPatchOp[]) {
  await workbench.applyOps(ops)
}

async function onInstall() {
  if (!canInstall.value) return
  if (overwrite.value) {
    const confirmed = await toast.confirm({
      title: t('importWorkbenchInstallTitle'),
      content: t('importWorkbenchOverwriteConfirm'),
    })
    if (!confirmed) return
  }
  await workbench.installPackage(overwrite.value)
}

async function onDownload() {
  const current = activeDraft.value
  if (!current?.package || !canDownload.value) return
  downloading.value = true
  try {
    const response = await workbenchApi.packageBlob(current.draft_id)
    await downloadResponse(response, current.package.filename)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    downloading.value = false
  }
}

function goModules() {
  void router.push('/modules')
}
</script>

<template>
  <div class="space-y-4">
    <DfAlert v-if="initialError" variant="danger" :title="t('importWorkbenchLoadErrorTitle')">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span>{{ initialError }}</span>
        <DfButton size="xs" variant="outline" @click="workbench.loadInitial()">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('importWorkbenchRetryLoad') }}</span>
        </DfButton>
      </div>
    </DfAlert>

    <div class="grid grid-cols-1 lg:grid-cols-[320px_minmax(0,1fr)] gap-4 items-start">
      <WorkbenchDraftList
        :profiles="profiles"
        :drafts="drafts"
        :active-draft-id="activeDraft?.draft_id || ''"
        :creating="creating"
        @create-template="workbench.createTemplateDraft"
        @create-file="workbench.createPlanDraft"
        @select="workbench.selectDraft"
        @refresh="workbench.refreshDrafts"
      />

      <div class="min-w-0">
        <DfLoadingState :loading="initialLoading" :loaded="loaded" :error="initialError" variant="form" />
        <DfEmptyState
          v-if="!activeDraft && !initialLoading"
          :title="t('importWorkbenchSelectDraftTitle')"
          :description="t('importWorkbenchSelectDraftDesc')"
        />

        <div v-else-if="activeDraft" class="space-y-4">
          <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 sm:p-5 space-y-3 text-xs">
            <div class="flex flex-wrap items-start justify-between gap-2.5">
              <div class="min-w-0 space-y-1">
                <h2 class="text-base font-semibold text-[var(--text-primary)] break-words">{{ draftTitle }}</h2>
                <p class="font-mono text-[11.5px] text-[var(--text-muted)]">
                  {{ activeDraft.runtime }} · {{ activeDraft.profile }} · v{{ activeDraft.plan_version }}
                </p>
              </div>
              <div class="flex flex-wrap items-center gap-1.5">
                <DfBadge :variant="statusBadgeVariant(activeDraft.status)">{{ t(statusLabelKey(activeDraft.status)) }}</DfBadge>
                <DfBadge v-if="activeDraft.install?.ok" variant="success">{{ t('importWorkbenchInstalledBadge') }}</DfBadge>
              </div>
            </div>

            <div class="flex flex-wrap gap-x-5 gap-y-1 text-[var(--text-secondary)]">
              <span>{{ t('importWorkbenchRevisionLabel', { revision: activeDraft.revision }) }}</span>
              <span class="font-mono">{{ t('importWorkbenchDigestLabel', { digest: shortDigest(activeDraft.base_digest) }) }}</span>
            </div>

            <DfAlert v-if="activeDraft.interrupted" variant="warning" :title="t('importWorkbenchInterruptedTitle')">
              {{ t('importWorkbenchInterruptedDesc') }}
            </DfAlert>

            <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-3.5 py-2.5">
              <span class="text-[var(--text-secondary)]">{{ t('importWorkbenchRunSmokeLabel') }}</span>
              <DfSwitch v-model="runSmoke" :label="t('importWorkbenchRunSmokeLabel')" :disabled="isReviewing" />
            </div>

            <div class="flex flex-wrap items-center gap-2.5">
              <DfButton size="sm" variant="primary" :loading="startingReview" :disabled="!canActOnDraft" @click="workbench.startReview(runSmoke)">
                <PlayCircle class="h-3.5 w-3.5" />
                <span>{{ isReviewing ? t('importWorkbenchReviewingButton') : t('importWorkbenchStartReview') }}</span>
              </DfButton>
              <DfButton size="sm" variant="outline" :loading="downloading" :disabled="!canDownload" @click="onDownload">
                <Download class="h-3.5 w-3.5" />
                <span>{{ t('importWorkbenchDownloadPackage') }}</span>
              </DfButton>
              <DfButton size="sm" variant="outline" :loading="installing" :disabled="!canInstall" @click="onInstall">
                <PackageCheck class="h-3.5 w-3.5" />
                <span>{{ t('importWorkbenchInstall') }}</span>
              </DfButton>
            </div>

            <div class="flex flex-wrap items-center justify-between gap-3">
              <div class="inline-flex items-center gap-2 text-xs text-[var(--text-secondary)]">
                <DfSwitch v-model="overwrite" :label="t('importWorkbenchOverwriteLabel')" />
                <span>{{ t('importWorkbenchOverwriteLabel') }}</span>
              </div>
              <DfButton v-if="activeDraft.install?.ok" size="xs" variant="ghost" @click="goModules">
                {{ t('importWorkbenchGoModules') }}
              </DfButton>
            </div>
          </section>

          <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 sm:p-5 space-y-3 text-xs">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('importWorkbenchValidationTitle') }}</h3>
              <div class="flex flex-wrap gap-2">
                <DfBadge :variant="(activeDraft.review?.blockers || 0) > 0 ? 'warning' : 'success'">
                  {{ t('importWorkbenchBlockerCount', { count: activeDraft.review?.blockers || 0 }) }}
                </DfBadge>
                <DfBadge variant="info">
                  {{ t('importWorkbenchWarningCount', { count: activeDraft.review?.warnings || 0 }) }}
                </DfBadge>
              </div>
            </div>
            <p v-if="isReviewing" class="text-[var(--text-secondary)]">{{ t('importWorkbenchReviewInProgressHint') }}</p>
            <ul v-if="visibleIssues.length" class="space-y-1.5">
              <li v-for="(issue, index) in visibleIssues" :key="`${issue.code}-${index}`" class="flex flex-wrap items-center gap-2">
                <DfBadge size="sm" :variant="issue.severity === 'blocker' ? 'danger' : 'warning'">
                  {{ issue.severity === 'blocker' ? t('importWorkbenchSeverityBlocker') : t('importWorkbenchSeverityWarning') }}
                </DfBadge>
                <span class="font-mono text-[11.5px] text-[var(--text-primary)]">{{ issue.code }}</span>
              </li>
            </ul>
            <div v-else-if="activeDraft.status === 'ready'" class="flex items-center gap-2 text-[var(--success)]">
              <CheckCircle2 class="h-4 w-4 shrink-0" />
              <span>{{ t('importWorkbenchAllChecksPassed') }}</span>
            </div>
          </section>

          <section v-if="reportSummary" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-2 text-xs">
            <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('importWorkbenchReportTitle') }}</h3>
            <p class="text-[var(--text-secondary)]">
              {{ reportSummary.module?.title || '' }} · {{ reportSummary.module?.version || '' }}
            </p>
            <p v-if="Number(reportSummary.doctor?.warnings || 0)" class="text-[var(--warning)]">
              {{ t('importWorkbenchReportWarnings', { count: Number(reportSummary.doctor?.warnings || 0) }) }}
            </p>
          </section>

          <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 sm:p-5 space-y-4">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('importWorkbenchSectionsTitle') }}</h3>
              <span v-if="isReviewing" class="inline-flex items-center gap-1.5 text-xs text-[var(--text-muted)]">
                <AlertTriangle class="h-3.5 w-3.5" />{{ t('importWorkbenchEditingLocked') }}
              </span>
            </div>
            <DfTabs v-model="activeSectionId" :items="sectionTabs" size="sm" />
            <WorkbenchSectionForm
              :draft-id="activeDraft.draft_id"
              :base-digest="activeDraft.base_digest"
              :section-id="activeSectionId"
              :plan="activePlan"
              :fields="activeSectionFields"
              :disabled="!canActOnDraft"
              :saving="patching"
              @save="onSaveSection"
            />
          </section>

          <section v-if="sourceDescriptor" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 sm:p-5 space-y-4">
            <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('importWorkbenchSourceAuthoringTitle') }}</h3>
            <WorkbenchSourceAuthoringPanel
              :plan="activePlan"
              :descriptor="sourceDescriptor"
              :disabled="!canActOnDraft"
            />
          </section>
        </div>
      </div>
    </div>
  </div>
</template>
