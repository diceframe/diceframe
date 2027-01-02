<script setup lang="ts">
import { AlertTriangle, CheckCircle2, Info, RefreshCw, ShieldCheck } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type {
  GameCreationPreviewResponse,
  PreviewSupportStatus,
} from './useCreationPreview'

defineProps<{
  supportStatus: PreviewSupportStatus
  loading: boolean
  preview: GameCreationPreviewResponse | null
  errorMessage: string
  canConfirm: boolean
  isConfirmed: boolean
  needsReconfirm: boolean
  explicitCreateReady?: boolean
  staleDiffs?: Array<{ id?: string; change: string }>
}>()

const emit = defineEmits<{
  'run-preview': []
  confirm: []
}>()

const { t } = useAppLocale()
</script>

<template>
  <div
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-2.5 text-xs"
    data-testid="create-preview-panel"
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
        <ShieldCheck class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('createPreviewTitle') }}</span>
      </div>
      <DfButton
        v-if="supportStatus !== 'unsupported'"
        size="xs"
        variant="outline"
        :disabled="loading"
        @click="emit('run-preview')"
      >
        <RefreshCw class="h-3 w-3" :class="loading ? 'animate-spin' : ''" />
        <span>{{ loading ? t('createPreviewLoading') : t('createPreviewCheckBtn') }}</span>
      </DfButton>
    </div>

    <div
      v-if="staleDiffs?.length"
      class="rounded-lg border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[var(--danger-soft)] p-2.5 space-y-1 text-[var(--danger)]"
      role="alert"
    >
      <div class="font-semibold flex items-center gap-1.5">
        <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
        <span>{{ t('createPreviewStaleCreateFailed') }}</span>
      </div>
      <ul class="list-disc pl-4 space-y-0.5">
        <li v-for="(diff, idx) in staleDiffs" :key="`${diff.change}-${idx}`">
          {{ diff.id ? `${diff.id}: ` : '' }}{{ diff.change }}
        </li>
      </ul>
    </div>

    <p v-if="supportStatus === 'unsupported'" class="flex items-start gap-1.5 text-[var(--text-muted)]">
      <Info class="h-3.5 w-3.5 shrink-0 mt-0.5" />
      <span>{{ t('createPreviewLegacyMode') }}</span>
    </p>

    <p v-else-if="errorMessage" class="flex items-start gap-1.5 text-[var(--danger)]" role="alert">
      <AlertTriangle class="h-3.5 w-3.5 shrink-0 mt-0.5" />
      <span>{{ errorMessage }}</span>
    </p>

    <template v-else-if="preview">
      <div
        v-if="preview.blockers?.length"
        class="rounded-lg border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[var(--danger-soft)] p-2.5 space-y-1 text-[var(--danger)]"
        role="alert"
      >
        <div class="font-semibold flex items-center gap-1.5">
          <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
          <span>{{ t('createPreviewBlockedTitle') }}</span>
        </div>
        <ul class="list-disc pl-4 space-y-0.5">
          <li v-for="(blocker, idx) in preview.blockers" :key="`${blocker.code}-${idx}`">
            {{ blocker.package_id ? `${blocker.package_id}: ` : '' }}{{ blocker.detail || blocker.code }}
          </li>
        </ul>
      </div>

      <div v-if="preview.ordered_modules?.length" class="space-y-1">
        <div class="text-[11px] font-medium text-[var(--text-muted)]">{{ t('createPreviewModulesTitle') }}</div>
        <ul class="space-y-1">
          <li
            v-for="mod in preview.ordered_modules"
            :key="mod.id"
            class="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 px-2.5 py-1.5"
          >
            <span class="font-mono text-[11px] text-[var(--text-primary)]">{{ mod.id }}</span>
            <span class="text-[11px] text-[var(--text-muted)]">
              {{ mod.reason === 'dependency' && mod.required_by?.length
                ? t('createPreviewReasonDependency', { by: mod.required_by.join(', ') })
                : t('createPreviewReasonRequested') }}
              <template v-if="mod.version"> · v{{ mod.version }}</template>
            </span>
          </li>
        </ul>
      </div>

      <div v-if="preview.warnings?.length" class="space-y-0.5 text-[var(--warning)]">
        <div v-for="(warn, idx) in preview.warnings" :key="idx">{{ warn }}</div>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-[var(--border-subtle)]">
        <span class="text-[11px] text-[var(--text-muted)]">
          {{ isConfirmed
            ? (explicitCreateReady ? t('createPreviewExplicitCreateReady') : t('createPreviewConfirmedHint'))
            : needsReconfirm
              ? t('createPreviewStaleHint')
              : t('createPreviewOnlyHint') }}
        </span>
        <DfButton
          v-if="!isConfirmed && canConfirm"
          size="xs"
          variant="primary"
          @click="emit('confirm')"
        >
          <CheckCircle2 class="h-3 w-3" />
          <span>{{ t('createPreviewConfirmBtn') }}</span>
        </DfButton>
      </div>
    </template>
  </div>
</template>
