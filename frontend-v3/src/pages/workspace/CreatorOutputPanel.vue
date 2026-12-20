<script setup lang="ts">
import { computed, ref } from 'vue'
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronUp, Sparkles, XCircle } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  result: Record<string, unknown> | null
}>()

const emit = defineEmits<{
  'ask-ai-fix': [summary: string]
}>()

const { t } = useAppLocale()
const showRaw = ref(false)

const isOk = computed(() => {
  if (!props.result) return true
  return props.result.ok !== false && props.result.valid !== false
})

const issues = computed<Array<{ level: 'error' | 'warning'; text: string }>>(() => {
  if (!props.result) return []
  const out: Array<{ level: 'error' | 'warning'; text: string }> = []
  const pushList = (raw: unknown, level: 'error' | 'warning') => {
    if (!Array.isArray(raw)) return
    for (const item of raw) {
      if (typeof item === 'string') out.push({ level, text: item })
      else if (item && typeof item === 'object') {
        const rec = item as Record<string, unknown>
        const path = rec.path ? `[${rec.path}] ` : ''
        out.push({ level, text: `${path}${rec.message || rec.error || rec.code || JSON.stringify(rec)}` })
      }
    }
  }
  pushList(props.result.errors, 'error')
  pushList(props.result.blockers, 'error')
  pushList(props.result.warnings, 'warning')
  if (Array.isArray(props.result.diagnostics)) {
    for (const d of props.result.diagnostics) {
      if (!d || typeof d !== 'object') continue
      const rec = d as Record<string, unknown>
      const lvl = String(rec.severity || rec.level || 'warning').toLowerCase() === 'error' ? 'error' : 'warning'
      const path = rec.path ? `[${rec.path}] ` : ''
      out.push({ level: lvl, text: `${path}${rec.message || rec.code || ''}` })
    }
  }
  return out
})

function requestAiFix() {
  const lines = issues.value.slice(0, 8).map(i => `- [${i.level}] ${i.text}`)
  const summary = lines.length
    ? lines.join('\n')
    : String(props.result?.message || '')
  emit('ask-ai-fix', summary)
}
</script>

<template>
  <div class="space-y-3 text-xs">
    <p v-if="!result" class="py-10 text-center text-[var(--text-muted)]">{{ t('noResults') }}</p>
    <template v-else>
      <div
        class="rounded-xl border px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 font-semibold"
        :class="isOk
          ? 'border-[var(--success)]/40 bg-[var(--success-soft)] text-[var(--success)]'
          : 'border-[var(--danger)]/45 bg-[var(--danger-soft)] text-[var(--danger)]'"
      >
        <span class="inline-flex items-center gap-2 min-w-0">
          <CheckCircle2 v-if="isOk" class="h-4 w-4 shrink-0" />
          <XCircle v-else class="h-4 w-4 shrink-0" />
          <span class="truncate">{{ result.message || (isOk ? t('testSucceeded') : t('testFailed')) }}</span>
        </span>
        <DfButton
          v-if="!isOk || issues.length"
          size="xs"
          variant="accent-soft"
          @click="requestAiFix"
        >
          <Sparkles class="h-3 w-3" />
          <span>{{ t('creatorAiFixIssues') }}</span>
        </DfButton>
      </div>

      <div v-if="issues.length" class="space-y-1.5 max-h-64 overflow-y-auto pr-1">
        <div
          v-for="(issue, idx) in issues"
          :key="idx"
          class="rounded-lg border px-2.5 py-2 flex items-start gap-2"
          :class="issue.level === 'error'
            ? 'border-[var(--danger)]/35 bg-[var(--danger-soft)]/50 text-[var(--danger)]'
            : 'border-[var(--warning)]/35 bg-[var(--warning-soft)]/50 text-[var(--warning)]'"
        >
          <XCircle v-if="issue.level === 'error'" class="h-3.5 w-3.5 shrink-0 mt-0.5" />
          <AlertTriangle v-else class="h-3.5 w-3.5 shrink-0 mt-0.5" />
          <span class="leading-relaxed break-all">{{ issue.text }}</span>
        </div>
      </div>

      <button
        type="button"
        class="inline-flex items-center gap-1 text-[11px] text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer"
        @click="showRaw = !showRaw"
      >
        <ChevronUp v-if="showRaw" class="h-3.5 w-3.5" />
        <ChevronDown v-else class="h-3.5 w-3.5" />
        <span>{{ t('creatorSourceMode') }}</span>
      </button>
      <pre
        v-if="showRaw"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/75 p-3 text-[11px] font-mono text-[var(--text-secondary)] overflow-auto max-h-64"
      >{{ JSON.stringify(result, null, 2) }}</pre>
    </template>
  </div>
</template>
