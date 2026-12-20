<script setup lang="ts">
import { computed } from 'vue'
import type { AgentApproval } from './api'
import { useAppLocale } from '@/lib/i18n'

type RecordValue = Record<string, unknown>

const props = withDefaults(defineProps<{
  approval?: AgentApproval | null
  result?: unknown
}>(), {
  approval: null,
  result: undefined,
})

const { t } = useAppLocale()

function asRecord(value: unknown): RecordValue {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as RecordValue) : {}
}

function asCount(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (Array.isArray(value)) return value.length
  return undefined
}

function asText(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function sourceResult(value: unknown): RecordValue {
  const outer = asRecord(value)
  const nested = asRecord(outer.result)
  return Object.keys(nested).length ? nested : outer
}

const preview = computed(() => asRecord(props.approval?.preview))
const previewSummary = computed(() => {
  const nested = asRecord(preview.value.summary)
  return Object.keys(nested).length ? nested : preview.value
})
const response = computed(() => sourceResult(props.result))
const executionState = computed(() => asRecord(props.approval?.execution_state))
const report = computed(() => {
  const stateReport = asRecord(executionState.value.report)
  if (Object.keys(stateReport).length) return stateReport
  const responseReport = asRecord(response.value.report)
  if (Object.keys(responseReport).length) return responseReport
  return response.value
})

function targetId(value: unknown): string {
  const item = asRecord(value)
  return asText(item.id) || asText(item.target_id) || asText(item.book_id) || asText(item.key)
}

function targetLabel(value: unknown): string {
  const item = asRecord(value)
  return asText(item.label) || asText(item.name) || targetId(item) || t('agentExecUnnamedTarget')
}

const targets = computed(() => {
  const rows = new Map<string, RecordValue>()
  const previewTargets = Array.isArray(preview.value.targets) ? preview.value.targets : []
  for (const raw of previewTargets) {
    const item = asRecord(raw)
    const id = targetId(item) || `target-${rows.size}`
    rows.set(id, { ...item, id, label: targetLabel(item), __execution: false })
  }
  const reportTargets = Array.isArray(report.value.targets) ? report.value.targets : []
  for (const raw of reportTargets) {
    const item = asRecord(raw)
    const id = targetId(item) || `target-${rows.size}`
    const merged = { ...(rows.get(id) || {}), ...item }
    rows.set(id, { ...merged, id, label: targetLabel(merged), __execution: true })
  }
  return [...rows.values()]
})

const summary = computed(() => {
  const source = Object.keys(report.value).length ? report.value : previewSummary.value
  return {
    total: asCount(source.total) ?? asCount(previewSummary.value.total),
    changed: asCount(source.changed_count) ?? asCount(previewSummary.value.changed_count),
    books: asCount(source.book_count) ?? asCount(previewSummary.value.book_count) ?? (targets.value.length || undefined),
    games: asCount(source.affected_games) ?? asCount(previewSummary.value.affected_games),
    succeeded: asCount(source.success_count),
    failed: asCount(source.failed_count),
    notExecuted: asCount(source.not_executed_count),
    unconfirmed: asCount(source.unconfirmed_count),
  }
})

const status = computed(() => asText(report.value.status) || asText(props.approval?.execution_status))
const audience = computed(() => {
  const value = asText(preview.value.audience)
  if (value === 'gm') return t('agentExecAudienceGm')
  if (value === 'public') return t('agentExecAudiencePublic')
  if (value === 'characters') return t('agentExecAudienceCharacters')
  return value
})
const hasExecution = computed(() => targets.value.some(item => item.__execution))

const fallbackFields = computed(() => {
  if (targets.value.length > 0) return []
  const src = Object.keys(preview.value).length ? preview.value : asRecord(props.approval?.arguments)
  return Object.entries(src)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .slice(0, 8)
    .map(([k, v]) => ({
      key: k,
      value: typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean'
        ? String(v)
        : Array.isArray(v)
          ? `${v.length} ${t('items')}`
          : t('agentExecStructuredValue'),
    }))
})

const visible = computed(() => targets.value.length > 0 || fallbackFields.value.length > 0 || Boolean(status.value))

function statusLabel(value: string): string {
  const keyMap: Record<string, string> = {
    succeeded: 'agentExecStatusCompleted',
    completed: 'agentExecStatusCompleted',
    failed: 'agentExecStatusFailed',
    failed_plan: 'agentExecStatusFailed',
    not_executed: 'agentExecStatusNotExecuted',
    unconfirmed: 'agentExecStatusUnconfirmed',
    partial: 'agentExecStatusPartial',
    cancelled: 'agentExecStatusCancelled',
    pending: 'agentExecStatusPending',
    running: 'agentExecStatusRunning',
    interrupted: 'agentExecStatusInterrupted',
  }
  const key = keyMap[value]
  return key ? t(key) : value
}

function statusClass(value: string): string {
  if (value === 'succeeded' || value === 'completed') return 'text-[var(--success)]'
  if (value === 'failed' || value === 'failed_plan') return 'text-[var(--danger)]'
  if (['partial', 'cancelled', 'interrupted', 'unconfirmed'].includes(value)) return 'text-[var(--warning)]'
  return 'text-[var(--text-muted)]'
}
</script>

<template>
  <section
    v-if="visible"
    class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/85 p-2.5 space-y-2 text-[11px]"
    data-testid="agent-execution-summary"
  >
    <div class="flex flex-wrap items-center gap-1.5">
      <strong class="text-[var(--text-primary)]">{{ t('agentExecPlanTitle') }}</strong>
      <span v-if="status" class="font-medium" :class="statusClass(status)">{{ statusLabel(status) }}</span>
      <span v-if="audience" class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-muted)]">{{ audience }}</span>
    </div>

    <div v-if="targets.length > 0" class="flex flex-wrap gap-1">
      <span v-if="summary.total !== undefined" class="px-1.5 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">
        {{ t('agentExecTotal') }} {{ summary.total }}
      </span>
      <span v-if="summary.changed !== undefined" class="px-1.5 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">
        {{ hasExecution ? t('agentExecChanged') : t('agentExecPlannedChanges') }} {{ summary.changed }}
      </span>
      <span v-if="summary.books !== undefined" class="px-1.5 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">
        {{ t('agentExecBooks') }} {{ summary.books }}
      </span>
      <span v-if="summary.games !== undefined" class="px-1.5 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">
        {{ t('agentExecGames') }} {{ summary.games }}
      </span>
      <span v-if="summary.succeeded !== undefined" class="px-1.5 py-0.5 rounded-full bg-[var(--success-soft)] text-[var(--success)]">
        {{ t('agentExecSucceeded') }} {{ summary.succeeded }}
      </span>
      <span v-if="summary.failed !== undefined" class="px-1.5 py-0.5 rounded-full bg-[var(--danger-soft)] text-[var(--danger)]">
        {{ t('agentExecFailed') }} {{ summary.failed }}
      </span>
      <span v-if="summary.notExecuted !== undefined" class="px-1.5 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-muted)]">
        {{ t('agentExecStatusNotExecuted') }} {{ summary.notExecuted }}
      </span>
      <span v-if="summary.unconfirmed" class="px-1.5 py-0.5 rounded-full bg-[var(--warning-soft)] text-[var(--warning)]">
        {{ t('agentExecStatusUnconfirmed') }} {{ summary.unconfirmed }}
      </span>
    </div>

    <details v-if="targets.length" open class="space-y-1">
      <summary class="text-[var(--text-muted)] cursor-pointer select-none">
        {{ t('agentExecTargetsCount', { count: targets.length }) }}
      </summary>
      <ul class="mt-1 space-y-1 max-h-40 overflow-y-auto">
        <li
          v-for="item in targets"
          :key="String(item.id)"
          class="rounded bg-[var(--bg-surface-2)]/70 px-2 py-1 space-y-0.5"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="font-medium text-[var(--text-primary)] truncate">{{ String(item.label) }}</span>
            <strong v-if="item.__execution" class="shrink-0" :class="statusClass(String(item.status || 'pending'))">
              {{ statusLabel(String(item.status || 'pending')) }}
            </strong>
          </div>
          <div class="flex flex-wrap gap-2 text-[10px] text-[var(--text-muted)]">
            <span v-if="item.total !== undefined">{{ t('agentExecTotal') }} {{ String(item.total) }}</span>
            <span v-if="item.changed_count !== undefined">
              {{ item.__execution ? t('agentExecChanged') : t('agentExecPlannedChanges') }} {{ String(item.changed_count) }}
            </span>
            <span v-if="item.affected_games !== undefined">
              {{ t('agentExecGames') }} {{ String(asCount(item.affected_games) ?? '') }}
            </span>
          </div>
          <p v-if="item.error" class="text-[10.5px] text-[var(--danger)] break-words">{{ String(item.error) }}</p>
        </li>
      </ul>
    </details>

    <dl v-else-if="fallbackFields.length" class="space-y-1">
      <div v-for="field in fallbackFields" :key="field.key" class="flex items-baseline justify-between gap-2 border-t border-[var(--border-subtle)]/50 pt-1 first:border-t-0 first:pt-0">
        <dt class="font-mono text-[10px] text-[var(--text-muted)] shrink-0">{{ field.key }}</dt>
        <dd class="text-[var(--text-primary)] text-right break-all line-clamp-2">{{ field.value }}</dd>
      </div>
    </dl>
  </section>
</template>
