<script setup lang="ts">
import { computed, ref } from 'vue'
import { Download, RefreshCw, Upload } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfField from '@/components/ui/DfField.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { handoffApi } from '@/api/endpoints'
import { ApiError, errorMessage } from '@/api/client'
import type { HandoffCatalogEntry, HandoffStrategy } from '@/api/modules/handoff'
import { downloadResponse } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

defineProps<{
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

const exportingId = ref('')
const selectedFile = ref<File | null>(null)
const importStrategy = ref<HandoffStrategy>('fast_forward')
const importingFile = ref(false)

const importStrategyOptions = computed(() => [
  { value: 'fast_forward', label: t('handoffStrategyFastForward') },
  { value: 'keep_both', label: t('handoffStrategyKeepBoth') },
  { value: 'overwrite', label: t('handoffStrategyOverwrite') },
])

function isConflictError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 409 || err.code === 'HANDOFF_CONFLICT')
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
  importingFile.value = true
  try {
    const res = await handoffApi.importPackage(file, importStrategy.value)
    selectedFile.value = null
    toast.success(t('handoffImportSuccess', { round: res.round_number ?? 0, memories: res.memories_restored ?? 0 }))
    emit('refresh')
  } catch (err) {
    if (isConflictError(err) && importStrategy.value === 'fast_forward') {
      const ok = await toast.confirm({
        title: t('handoffConflictTitle'),
        content: t('handoffConflictOverwriteConfirm'),
        danger: true,
      })
      if (ok) {
        try {
          const retry = await handoffApi.importPackage(file, 'overwrite')
          selectedFile.value = null
          toast.success(t('handoffImportSuccess', { round: retry.round_number ?? 0, memories: retry.memories_restored ?? 0 }))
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
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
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
            <div class="min-w-0 flex-1 space-y-1">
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
            <DfButton
              size="xs"
              variant="primary"
              :loading="exportingId === entry.sync_id"
              :disabled="Boolean(exportingId)"
              @click="exportHandoffFile(entry)"
            >
              <Download class="h-3.5 w-3.5" />
              <span>{{ t('handoffExportAction') }}</span>
            </DfButton>
          </div>
        </div>
      </DfLoadingState>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
      <div>
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('handoffImportTitle') }}</h3>
        <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ t('handoffImportDesc') }}</p>
      </div>

      <DfFilePicker
        v-model:file="selectedFile"
        :disabled="importingFile"
        :button-label="t('handoffPickFileAction')"
        :placeholder="t('handoffPickFilePlaceholder')"
      />

      <div class="flex flex-wrap items-end justify-between gap-3">
        <DfField :label="t('handoffImportStrategyLabel')" class="min-w-[220px] flex-1">
          <DfSelect
            v-model="importStrategy"
            :options="importStrategyOptions"
            :aria-label="t('handoffImportStrategyLabel')"
          />
        </DfField>
        <DfButton
          size="sm"
          variant="primary"
          :disabled="!selectedFile"
          :loading="importingFile"
          @click="importHandoffFile"
        >
          <Upload class="h-3.5 w-3.5" />
          <span>{{ t('handoffImportAction') }}</span>
        </DfButton>
      </div>
    </section>
  </div>
</template>
