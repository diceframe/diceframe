<script setup lang="ts">
import { computed, ref } from 'vue'
import { QrCode, ScanLine, Download, RefreshCw, Upload } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfField from '@/components/ui/DfField.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import HandoffQrDialog from './HandoffQrDialog.vue'
import { handoffApi } from '@/api/endpoints'
import { ApiError, errorMessage } from '@/api/client'
import type { HandoffCatalogEntry, HandoffStrategy, QrPreview } from '@/api/modules/handoff'
import { downloadResponse } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

defineProps<{
  qrAvailable: boolean
  catalog: HandoffCatalogEntry[]
  loading: boolean
  loaded: boolean
  error: string
}>()

const emit = defineEmits<{
  refresh: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const qr = ref<InstanceType<typeof HandoffQrDialog> | null>(null)

const exportingId = ref('')
const selectedFile = ref<File | null>(null)
const importStrategy = ref<HandoffStrategy>('fast_forward')
const importingFile = ref(false)
const preview = ref<QrPreview | null>(null)
const conflict = ref(false)

function selectFile(file: File | null, summary: QrPreview | null = null) {
  selectedFile.value = file
  preview.value = summary
  conflict.value = false
  importStrategy.value = 'fast_forward'
  if (file && summary) {
    toast.success(t('handoffQrReview'))
  }
}

const importStrategyOptions = computed(() => [
  { value: 'fast_forward', label: t('handoffStrategyFastForward') },
  { value: 'copy', label: t('handoffStrategyKeepBoth') },
  { value: 'overwrite', label: t('handoffStrategyOverwrite') },
])

function isConflictError(err: unknown): boolean {
  return err instanceof ApiError && (err.code === 'HANDOFF_CONFLICT' || (err.status === 409 && !err.code))
}

async function exportHandoffFile(entry: HandoffCatalogEntry) {
  exportingId.value = entry.sync_id
  try {
    const res = await handoffApi.exportPackage(entry.sync_id)
    const fallback = `${entry.sync_id}.dfhandoff.zip`
    const savedName = await downloadResponse(res, fallback)
    toast.success(t('handoffExportSuccess', { name: savedName }))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    exportingId.value = ''
  }
}

async function importHandoffFile() {
  const file = selectedFile.value
  if (!file) return
  if (importStrategy.value === 'overwrite' && !await toast.confirm({
    title: t('handoffStrategyOverwrite'), content: t('handoffQrOverwrite'), danger: true,
  })) return
  importingFile.value = true
  try {
    const res = await handoffApi.importPackage(file, importStrategy.value)
    selectFile(null)
    toast.success(t('handoffImportSuccess', { round: res.round_number ?? 0, memories: res.memory_count ?? res.memories_restored ?? 0 }))
    emit('refresh')
  } catch (err) {
    if (isConflictError(err) && importStrategy.value === 'fast_forward') {
      if (preview.value) {
        conflict.value = true
        importStrategy.value = 'copy'
        return
      }
      const ok = await toast.confirm({
        title: t('handoffConflictTitle'),
        content: t('handoffConflictOverwriteConfirm'),
        danger: true,
      })
      if (ok) {
        try {
          const retry = await handoffApi.importPackage(file, 'overwrite')
          selectedFile.value = null
          toast.success(t('handoffImportSuccess', { round: retry.round_number ?? 0, memories: retry.memory_count ?? retry.memories_restored ?? 0 }))
          emit('refresh')
          return
        } catch (retryErr) {
          toast.error(errorMessage(retryErr))
          return
        }
      }
      return
    }
    toast.error(errorMessage(err))
  } finally {
    importingFile.value = false
  }
}
</script>

<template>
  <div class="space-y-4">
    <HandoffQrDialog v-if="qrAvailable" ref="qr" kind="game" @received="selectFile" />
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 sm:p-5 space-y-4">
      <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('handoffImportTitle') }}</h3>
          <p class="text-xs text-[var(--text-muted)] mt-1 leading-relaxed">{{ t('handoffImportDesc') }}</p>
        </div>
        <DfButton v-if="preview" size="sm" variant="outline" :disabled="importingFile" @click="selectFile(null)">
          {{ t('cancel') }}
        </DfButton>
        <DfButton v-else-if="qrAvailable" size="sm" variant="primary" class="w-full sm:w-auto" :disabled="importingFile" @click="qr?.scan()">
          <ScanLine class="size-4" />{{ t('handoffQrReceiveGame') }}
        </DfButton>
      </div>

      <div v-if="preview" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/25 p-4 space-y-1 text-sm" role="status">
        <strong class="break-words text-[var(--text-primary)]">{{ preview.world_name }}</strong>
        <p class="text-xs text-[var(--text-secondary)]">{{ t('handoffRemoteSummary', { round: preview.round_number, memories: preview.memory_count }) }}</p>
        <p class="text-xs text-[var(--accent-strong)]">{{ conflict && importStrategy === 'copy' ? t('handoffQrConflict') : t('handoffQrReview') }}</p>
      </div>
      <DfFilePicker
        v-if="!preview"
        :file="selectedFile"
        @update:file="selectFile"
        :disabled="importingFile"
        :button-label="t('handoffPickFileAction')"
        :placeholder="t('handoffPickFilePlaceholder')"
      />

      <div v-if="selectedFile" class="flex flex-wrap items-end justify-between gap-3">
        <DfField :label="t('handoffImportStrategyLabel')" class="min-w-[220px] flex-1">
          <DfSelect
            v-model="importStrategy"
            :disabled="importingFile"
            :options="importStrategyOptions"
            :aria-label="t('handoffImportStrategyLabel')"
          />
        </DfField>
        <DfButton
          size="sm"
          variant="primary"
          class="w-full sm:w-auto"
          :loading="importingFile"
          @click="importHandoffFile"
        >
          <Upload class="h-3.5 w-3.5" />
          <span>{{ t('handoffImportAction') }}</span>
        </DfButton>
      </div>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 sm:p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="min-w-0 flex-1">
          <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('handoffExportTitle') }}</h3>
          <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ t('handoffExportDesc') }}</p>
        </div>
        <DfButton size="xs" :loading="loading" @click="emit('refresh')">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('refresh') }}</span>
        </DfButton>
      </div>

      <DfLoadingState
        :loading="loading"
        :loaded="loaded"
        :error="error"
        variant="list"
        :count="3"
        @retry="emit('refresh')"
      >
        <DfEmptyState
          v-if="!catalog.length"
          :title="t('handoffCatalogEmptyTitle')"
          :description="t('handoffCatalogEmptyDesc')"
        />
        <div v-else class="divide-y divide-[var(--border-subtle)] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50">
          <div
            v-for="entry in catalog"
            :key="entry.sync_id"
            class="p-3.5 flex flex-wrap items-center justify-between gap-3"
          >
            <div class="min-w-0 w-full sm:flex-1 space-y-1">
              <div class="flex flex-wrap items-center gap-2">
                <strong class="text-[13.5px] font-semibold text-[var(--text-primary)] truncate">
                  {{ entry.world_name || entry.game_key || entry.sync_id }}
                </strong>
                <DfBadge v-if="entry.rule_name" size="sm">{{ entry.rule_name }}</DfBadge>
              </div>
              <p class="text-xs text-[var(--text-muted)]">
                {{ t('handoffLocalSummary', { round: entry.round_number, memories: entry.memory_count }) }}
              </p>
            </div>
            <div class="flex flex-wrap gap-2">
              <DfButton
                v-if="qrAvailable"
                size="xs" variant="primary"
                @click="qr?.send(
                  { kind: 'game', sync_id: entry.sync_id }, entry.world_name || entry.sync_id,
                  t('handoffLocalSummary', { round: entry.round_number, memories: entry.memory_count }),
                )"
              >
                <QrCode class="size-4" />{{ t('handoffQrSendGame') }}
              </DfButton>
              <DfButton
                size="xs"
                variant="default"
                :loading="exportingId === entry.sync_id"
                :disabled="Boolean(exportingId)"
                @click="exportHandoffFile(entry)"
              >
                <Download class="h-3.5 w-3.5" />
                <span>{{ t('handoffExportAction') }}</span>
              </DfButton>
            </div>
          </div>
        </div>
      </DfLoadingState>
    </section>
  </div>
</template>
