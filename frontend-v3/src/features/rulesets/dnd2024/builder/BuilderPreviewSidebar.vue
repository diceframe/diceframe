<script setup lang="ts">
import { computed, ref } from 'vue'
import { CheckCircle2, CircleAlert, Shield } from 'lucide-vue-next'
import SheetManual from '@/features/rulesets/workbench/components/SheetManual.vue'
import type { CharacterSheetProjection, EvaluationStatus, WorkbenchPage } from '@/features/rulesets/workbench'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  sheet: CharacterSheetProjection | null
  isReady: boolean
  evaluationStatus: EvaluationStatus
  issueCount: number
}>()

const { t } = useAppLocale()

const activePage = ref<WorkbenchPage | null>(null)
const hasContent = computed(() =>
  (props.sheet?.sections || []).some(sec => (sec.entries?.length || 0) > 0),
)
</script>

<template>
  <aside class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-3 h-full overflow-y-auto" data-testid="builder-preview-sidebar">
    <div class="flex items-center justify-between gap-2 pb-2 border-b border-[var(--border-subtle)]">
      <span class="text-xs font-bold text-[var(--text-primary)] inline-flex items-center gap-1.5">
        <Shield class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('builderLivePreviewTitle') }}
      </span>
      <span
        class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10.5px] font-semibold"
        :class="isReady ? 'bg-[var(--success-soft)] text-[var(--success)]' : 'bg-[var(--warning-soft)] text-[var(--warning)]'"
      >
        <CheckCircle2 v-if="isReady" class="h-3 w-3" />
        <CircleAlert v-else class="h-3 w-3" />
        <span>{{ isReady ? t('ready') : `${issueCount}` }}</span>
      </span>
    </div>

    <p v-if="!hasContent" class="text-[11.5px] text-[var(--text-muted)] py-6 text-center">
      {{ evaluationStatus === 'pending' ? t('loading') : t('builderPreviewPlaceholder') }}
    </p>

    <SheetManual
      v-else
      :projection="sheet"
      :active-page="activePage"
      compact
      readonly
      @update:active-page="activePage = $event"
    />
  </aside>
</template>
