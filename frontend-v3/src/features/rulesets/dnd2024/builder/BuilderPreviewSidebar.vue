<script setup lang="ts">
import { computed } from 'vue'
import { CheckCircle2, CircleAlert, Shield } from 'lucide-vue-next'
import type { CharacterSheetProjection, EvaluationStatus } from '@/features/rulesets/workbench'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  sheet: CharacterSheetProjection | null
  isReady: boolean
  evaluationStatus: EvaluationStatus
  issueCount: number
}>()

const { t } = useAppLocale()

const visibleSections = computed(() =>
  (props.sheet?.sections || []).filter(sec => (sec.entries?.length || 0) > 0),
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

    <p v-if="!visibleSections.length" class="text-[11.5px] text-[var(--text-muted)] py-6 text-center">
      {{ evaluationStatus === 'pending' ? t('loading') : t('builderPreviewPlaceholder') }}
    </p>

    <div v-else class="space-y-3">
      <section v-for="sec in visibleSections" :key="sec.id" class="space-y-1.5">
        <h5 class="text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ sec.title }}</h5>
        <div class="space-y-1">
          <div
            v-for="entry in (sec.entries || []).slice(0, 10)"
            :key="entry.id"
            class="flex items-baseline justify-between gap-2 rounded-lg bg-[var(--bg-surface-1)]/75 px-2.5 py-1 text-[11.5px]"
          >
            <span class="text-[var(--text-secondary)] truncate">{{ entry.label }}</span>
            <strong class="font-mono text-[var(--text-primary)] shrink-0 text-right">{{ entry.value }}</strong>
          </div>
        </div>
      </section>
    </div>
  </aside>
</template>
