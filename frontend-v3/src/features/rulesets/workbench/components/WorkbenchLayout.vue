<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import { formatWorkbenchError } from '../errors'
import {
  diffCountsByPage,
  issueCountsByPage,
  seenCharacterIdOf,
  seenRevisionKey,
} from '../sheetPages'
import DepthControl from './DepthControl.vue'
import DetailDrawer from './DetailDrawer.vue'
import SheetManual from './SheetManual.vue'
import WorkbenchWorkspace from './WorkbenchWorkspace.vue'
import type { WorkbenchPage } from '../uiState'
import type { CharacterWorkbench } from '../workbenchTypes'
import type {
  CharacterSheetProjection,
  DepthLayer,
  PlanOption,
  SheetEmptySlot,
  SheetEntry,
} from '../types.gen'

const props = withDefaults(defineProps<{
  workbench: CharacterWorkbench
  projection?: CharacterSheetProjection | null
  compact?: boolean
  showWorkshop?: boolean
}>(), {
  projection: undefined,
  compact: false,
  showWorkshop: false,
})

const { t } = useAppLocale()

const focusRequirementId = ref<string | null>(null)
const drawerOpen = ref(false)
const drawerEntry = ref<SheetEntry | null>(null)
const drawerOption = ref<PlanOption | null>(null)

const ui = computed(() => props.workbench.ui.value)
const readiness = computed(() => props.workbench.readiness.value)
const errorCount = computed(() => (
  props.workbench.issues.value.filter((issue) => (issue.severity ?? 'error') === 'error').length
))
const lastError = computed(() => props.workbench.lastError.value)
const requiresReload = computed(() => props.workbench.requiresReload.value)
const evaluationStatus = computed(() => props.workbench.evaluationStatus.value)
const projection = computed(() => (
  props.projection !== undefined ? props.projection : (props.workbench.evaluation.value?.sheet ?? null)
))
const issueCounts = computed(() => issueCountsByPage(props.workbench.plan.value, props.workbench.issues.value))
const diff = computed(() => props.workbench.evaluation.value?.diff ?? null)
const layers = computed<DepthLayer[]>(() => (props.showWorkshop ? ['guided', 'full', 'workshop'] : ['guided', 'full']))

const seenCharacterId = computed(() => seenCharacterIdOf(props.workbench.target))
const seenRevision = computed(() => seenRevisionKey(props.workbench.evaluation.value))
const seenPages = ref<WorkbenchPage[]>([])
watch([seenCharacterId, seenRevision], ([characterId, revision]) => {
  if (characterId && revision) props.workbench.migrateLegacySeenPages(characterId, revision)
  seenPages.value = characterId && revision
    ? props.workbench.loadSeenPages(characterId, revision)
    : []
}, { immediate: true })

function onPageViewed(page: WorkbenchPage): void {
  const characterId = seenCharacterId.value
  const revision = seenRevision.value
  if (!characterId || !revision || seenPages.value.includes(page)) return
  const counts = diffCountsByPage(projection.value, diff.value)
  if ((counts[page]?.added ?? 0) <= 0) return
  props.workbench.markPageSeen(characterId, revision, page)
  seenPages.value = [...seenPages.value, page]
}

function onPage(page: WorkbenchPage): void {
  props.workbench.setPage(page)
}

function onSelectSlot(slot: SheetEmptySlot): void {
  const id = slot.requirement_id
  if (!id) return
  const requirement = props.workbench.plan.value?.requirements.find((row) => row.id === id)
  if (!requirement) return
  props.workbench.followRequirement(requirement)
  if (focusRequirementId.value === requirement.id) {
    focusRequirementId.value = null
    void nextTick(() => {
      focusRequirementId.value = requirement.id
    })
  } else {
    focusRequirementId.value = requirement.id
  }
}

function openEntry(entry: SheetEntry): void {
  drawerEntry.value = entry
  drawerOption.value = null
  drawerOpen.value = true
}

function openInspect(option: PlanOption): void {
  drawerOption.value = option
  drawerEntry.value = null
  drawerOpen.value = true
}
</script>

<template>
  <div data-testid="workbench-layout" :data-compact="compact ? 'true' : 'false'" class="space-y-3">
    <div
      data-testid="workbench-topbar"
      class="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3 py-2"
    >
      <DepthControl
        :model-value="ui.depth"
        :layers="layers"
        @update:model-value="workbench.setDepth"
      />
      <div class="flex flex-wrap items-center gap-2">
        <span v-if="readiness === 'ready'" data-testid="workbench-ready" class="rounded-md border border-[var(--border-subtle)] px-2 py-0.5 text-xs text-[var(--accent-strong)]">
          {{ t('workbenchWorkspace.ready') }}
        </span>
        <span v-else data-testid="workbench-readiness" class="rounded-md border border-[var(--border-subtle)] px-2 py-0.5 text-xs text-[var(--text-muted)]">
          {{ t('workbenchWorkspace.incompleteReadiness', { count: errorCount }) }}
        </span>
        <slot name="actions" />
      </div>
    </div>

    <div data-testid="workbench-banner" class="space-y-1">
      <div v-if="lastError" class="flex flex-wrap items-center gap-2 text-xs text-[var(--danger)]">
        <span data-testid="workbench-banner-error">{{ formatWorkbenchError(t, lastError) }}</span>
        <DfButton variant="ghost" size="xs" data-testid="workbench-dismiss-error" @click="workbench.dismissError()">{{ t('close') }}</DfButton>
      </div>
      <div v-if="requiresReload" class="flex flex-wrap items-center gap-2 text-xs text-[var(--text-secondary)]">
        <span data-testid="workbench-reload-required">{{ t('workbenchWorkspace.reloadRequired') }}</span>
        <DfButton size="xs" data-testid="workbench-reload" @click="workbench.refresh()">{{ t('workbenchWorkspace.reload') }}</DfButton>
      </div>
      <div v-if="evaluationStatus === 'error' && !lastError" class="flex flex-wrap items-center gap-2 text-xs text-[var(--text-secondary)]">
        <span data-testid="workbench-evaluating-failed">{{ t('workbenchWorkspace.evaluatingFailed') }}</span>
        <DfButton size="xs" data-testid="workbench-retry-evaluate" @click="workbench.requestEvaluate()">{{ t('workbenchWorkspace.retryEvaluate') }}</DfButton>
      </div>
      <p v-if="evaluationStatus === 'pending'" data-testid="workbench-evaluating" class="text-xs text-[var(--text-muted)]">
        {{ t('workbenchWorkspace.evaluating') }}
      </p>
      <p v-if="evaluationStatus === 'stale'" data-testid="workbench-stale" class="text-xs text-[var(--text-muted)]">
        {{ t('workbenchSheet.staleHint') }}
      </p>
    </div>

    <div :class="compact ? 'grid grid-cols-1 gap-4' : 'grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(320px,440px)]'">
      <WorkbenchWorkspace
        :workbench="workbench"
        :focus-requirement-id="focusRequirementId"
        @inspect-option="openInspect"
      />
      <div :class="compact ? '' : 'lg:sticky lg:top-4 lg:max-h-[calc(100vh-6rem)] lg:overflow-y-auto'">
        <SheetManual
          :projection="projection"
          :active-page="ui.page"
          :compact="compact"
          :diff="diff"
          :issue-counts="issueCounts"
          :seen-pages="seenPages"
          @update:active-page="onPage"
          @page-viewed="onPageViewed"
          @select-entry="openEntry"
          @select-slot="onSelectSlot"
        />
      </div>
    </div>

    <DetailDrawer
      :open="drawerOpen"
      :entry="drawerEntry"
      :option="drawerOption"
      @update:open="drawerOpen = $event"
    />
  </div>
</template>
