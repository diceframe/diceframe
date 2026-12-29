<script setup lang="ts">
import { computed, toRef } from 'vue'
import { AlertTriangle, Eye, RefreshCw, X } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge, { type DfBadgeVariant } from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfSelect, { type DfSelectOption } from '@/components/ui/DfSelect.vue'
import { surfaceComponent } from '@/features/views/surfaceRegistry'
import type { ViewActionPayload } from '@/features/views/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { encodeRecordKey, useCreatorDraftPreview } from '../useCreatorDraftPreview'

const props = defineProps<{
  projectId: string
  savedRevision?: number
  isDirty: boolean
  open: boolean
  activeFilePath?: string
}>()

const emit = defineEmits<{
  close: []
}>()

const { t, locale } = useAppLocale()
const toast = useToastStore()

const preview = useCreatorDraftPreview({
  projectId: toRef(props, 'projectId'),
  savedRevision: toRef(props, 'savedRevision'),
  language: computed(() => String(locale.value || '')),
  active: toRef(props, 'open'),
  activeFilePath: computed(() => String(props.activeFilePath || '')),
})

const selectedKeyModel = computed({
  get: () => preview.selectedKey.value,
  set: (value: string | number) => preview.selectRecord(String(value || '')),
})

const needsRecordSelection = computed(() => preview.hasViews.value && preview.records.value.length > 0 && !preview.selectedKey.value)

const recordOptions = computed<DfSelectOption[]>(() => {
  const opts = preview.records.value.map(item => ({
    value: encodeRecordKey(item.target_kind, item.record_id),
    label: `${item.title} (${item.kind}:${item.record_id})`,
  }))
  if (needsRecordSelection.value || preview.selectedRecordMissing.value) {
    return [
      { value: preview.selectedKey.value, label: t('views.selectPlaceholder'), disabled: true },
      ...opts,
    ]
  }
  return opts
})

const packageBadgeVariant = computed<DfBadgeVariant>(() => {
  if (preview.packageCheckStatus.value === 'passed') return 'success'
  if (preview.packageCheckStatus.value === 'failed') return 'danger'
  return 'warning'
})

const packageBadgeLabel = computed(() => {
  if (preview.packageCheckStatus.value === 'passed') return t('creatorDraftPreviewHostCheckPassed')
  if (preview.packageCheckStatus.value === 'failed') return t('creatorDraftPreviewHostCheckFailed')
  return t('creatorDraftPreviewHostCheckUnchecked')
})

const summaryCounts = computed(() => {
  const counts = preview.summary.value?.resource_counts
  return counts ? Object.entries(counts) : []
})

function onPreviewAction(_payload: ViewActionPayload) {
  toast.info(t('views.previewActionHint'))
}

function onDiagnostic(code: string) {
  if (code) console.debug('[creator-draft-views]', code)
}
</script>

<template>
  <aside
    v-if="open"
    data-testid="creator-draft-preview-panel"
    class="shrink-0 flex flex-col min-h-0 max-h-[46%] lg:max-h-none lg:w-[344px] xl:w-[376px] border-t lg:border-t-0 lg:border-l border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/35 overflow-hidden"
  >
    <div class="shrink-0 px-3.5 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 space-y-2">
      <div class="flex items-center justify-between gap-2">
        <div class="flex items-center gap-1.5 min-w-0">
          <Eye class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
          <h3 class="text-xs font-semibold text-[var(--text-primary)] truncate">
            {{ t('creatorDraftPreviewTitle') }}
          </h3>
        </div>
        <div class="flex items-center gap-1 shrink-0">
          <DfButton
            size="xs"
            variant="ghost"
            :loading="preview.loading.value"
            :aria-label="t('creatorDraftPreviewRefresh')"
            :title="t('creatorDraftPreviewRefresh')"
            data-testid="creator-draft-preview-refresh"
            @click="preview.refresh()"
          >
            <RefreshCw class="h-3.5 w-3.5" />
          </DfButton>
          <DfButton
            size="xs"
            variant="ghost"
            :aria-label="t('close')"
            :title="t('close')"
            @click="emit('close')"
          >
            <X class="h-3.5 w-3.5" />
          </DfButton>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-1.5">
        <DfBadge v-if="preview.projectedRevision.value !== undefined" size="sm" variant="accent">
          {{ t('creatorDraftPreviewRevisionBadge', { revision: preview.projectedRevision.value }) }}
        </DfBadge>
        <DfBadge
          v-if="preview.response.value"
          size="sm"
          dot
          :variant="packageBadgeVariant"
          data-testid="creator-draft-preview-host-check"
        >
          {{ packageBadgeLabel }}
        </DfBadge>
      </div>

      <DfSelect
        v-if="preview.hasViews.value && recordOptions.length"
        v-model="selectedKeyModel"
        size="xs"
        class="w-full"
        :options="recordOptions"
        :aria-label="t('creatorDraftPreviewSelectRecord')"
        data-testid="creator-draft-preview-record-select"
      />
    </div>

    <div class="flex-1 min-h-0 overflow-y-auto p-3.5 space-y-3">
      <DfAlert
        v-if="isDirty"
        variant="warning"
        data-testid="creator-draft-preview-unsaved-alert"
      >
        {{ t('creatorDraftPreviewUnsavedHint', { revision: preview.projectedRevision.value ?? 0 }) }}
      </DfAlert>

      <DfAlert
        v-if="preview.packageCheckStatus.value === 'failed' && preview.packageCheckErrors.value.length"
        variant="warning"
        data-testid="creator-draft-preview-host-check-errors"
      >
        {{ preview.packageCheckErrors.value[0] }}
      </DfAlert>

      <p
        v-if="preview.loading.value && !preview.surfaces.value.length"
        class="text-xs text-[var(--text-muted)]"
        data-testid="creator-draft-preview-loading"
      >
        {{ t('views.loading') }}
      </p>

      <div
        v-else-if="preview.isFailure.value"
        class="space-y-2"
        data-testid="creator-draft-preview-error"
      >
        <DfAlert variant="danger">
          {{ preview.errorText.value || t('creatorDraftPreviewFailed') }}
          <template v-if="preview.selectedRecordMissing.value && preview.records.value.length" #action>
            <DfButton
              size="xs"
              variant="outline"
              data-testid="creator-draft-preview-reset-record"
              @click="preview.resetSelection()"
            >
              {{ t('creatorDraftPreviewResetRecord') }}
            </DfButton>
          </template>
        </DfAlert>
        <ul
          v-if="preview.diagnostics.value.length"
          class="space-y-1 text-xs text-[var(--danger)]"
        >
          <li
            v-for="(diag, idx) in preview.diagnostics.value"
            :key="`${diag.code}:${idx}`"
            class="flex items-start gap-1.5 rounded-lg border border-[var(--danger)]/30 bg-[var(--danger-soft)]/40 px-2.5 py-1.5"
          >
            <AlertTriangle class="h-3.5 w-3.5 shrink-0 mt-0.5" />
            <span class="break-all">
              <strong class="font-mono">{{ diag.code }}</strong>
              <template v-if="diag.detail || diag.message"> — {{ diag.detail || diag.message }}</template>
            </span>
          </li>
        </ul>
      </div>

      <div
        v-else-if="preview.surfaces.value.length"
        class="space-y-3"
        data-testid="creator-draft-preview-surfaces"
      >
        <component
          :is="surfaceComponent(surface.surface)"
          v-for="surface in preview.surfaces.value"
          :key="`${surface.surface}:${surface.view_id}:${preview.selectedKey.value}`"
          :projection="surface"
          @action="onPreviewAction"
          @diagnostic="onDiagnostic"
        />
      </div>

      <div
        v-else-if="preview.response.value && !preview.hasViews.value && preview.summary.value"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2 text-xs"
        data-testid="creator-draft-preview-summary"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="font-semibold text-[var(--text-primary)]">
            {{ preview.summary.value.name || preview.summary.value.id }}
          </span>
          <DfBadge size="sm" variant="neutral">
            {{ t('creatorDraftPreviewNoViewsBadge') }}
          </DfBadge>
        </div>
        <p v-if="preview.summary.value.description" class="text-[var(--text-secondary)]">
          {{ preview.summary.value.description }}
        </p>
        <div v-if="summaryCounts.length" class="flex flex-wrap gap-1.5">
          <DfBadge v-for="[dir, count] in summaryCounts" :key="dir" size="sm" variant="neutral">
            {{ dir }}: {{ count }}
          </DfBadge>
        </div>
      </div>

      <DfEmptyState
        v-else-if="needsRecordSelection"
        :title="t('creatorDraftPreviewSelectRecord')"
      />

      <DfEmptyState
        v-else
        :title="t('views.emptySurface')"
        :description="t('creatorDraftPreviewEmptyHint')"
      />
    </div>
  </aside>
</template>
