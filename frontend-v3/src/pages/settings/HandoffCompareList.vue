<script setup lang="ts">
import { ArrowDownToLine, ArrowUpFromLine } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import type { HandoffCompareRow, HandoffCompareStatus } from '@/api/modules/handoff'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  items: HandoffCompareRow[]
  busyId?: string
  legacyMode?: boolean
  pushLabel?: string
  pullLabel?: string
}>()

const emit = defineEmits<{
  pull: [row: HandoffCompareRow]
  push: [row: HandoffCompareRow]
}>()

const { t } = useAppLocale()

function badgeVariant(status: HandoffCompareStatus): 'success' | 'warning' | 'danger' | 'accent' | 'neutral' {
  switch (status) {
    case 'up_to_date': return 'success'
    case 'remote_newer':
    case 'remote_only': return 'accent'
    case 'local_newer':
    case 'local_only': return 'warning'
    case 'conflict': return 'danger'
    default: return 'neutral'
  }
}

function statusLabel(status: HandoffCompareStatus): string {
  switch (status) {
    case 'up_to_date': return t('handoffStatusUpToDate')
    case 'remote_newer': return t('handoffStatusRemoteNewer')
    case 'local_newer': return t('handoffStatusLocalNewer')
    case 'local_only': return t('handoffStatusLocalOnly')
    case 'remote_only': return t('handoffStatusRemoteOnly')
    case 'conflict': return t('handoffStatusConflict')
  }
}
</script>

<template>
  <DfEmptyState
    v-if="!items.length"
    :title="t('handoffCompareEmptyTitle')"
    :description="t('handoffCompareEmptyDesc')"
  />
  <div v-else class="divide-y divide-[var(--border-subtle)] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50">
    <div
      v-for="row in items"
      :key="row.sync_id"
      class="p-3.5 flex flex-wrap items-center justify-between gap-3"
    >
      <div class="min-w-0 flex-1 space-y-1">
        <div class="flex flex-wrap items-center gap-2">
          <strong class="text-[13.5px] font-semibold text-[var(--text-primary)] truncate">
            {{ row.world_name || row.sync_id }}
          </strong>
          <DfBadge :variant="badgeVariant(row.status)" size="sm">
            {{ statusLabel(row.status) }}
          </DfBadge>
        </div>
        <div class="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-[var(--text-muted)]">
          <span v-if="row.rule_name">{{ row.rule_name }}</span>
          <span v-if="row.local">
            {{ t('handoffLocalSummary', { round: row.local.round_number, memories: row.local.memory_count }) }}
          </span>
          <span v-if="row.remote">
            {{ t('handoffRemoteSummary', { round: row.remote.round_number, memories: row.remote.memory_count }) }}
          </span>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2 shrink-0">
        <DfButton
          v-if="row.remote"
          size="xs"
          :variant="row.status === 'remote_newer' || row.status === 'remote_only' ? 'primary' : 'default'"
          :loading="busyId === `pull:${row.sync_id}`"
          :disabled="Boolean(busyId)"
          @click="emit('pull', row)"
        >
          <ArrowDownToLine class="h-3.5 w-3.5" />
          <span>{{ pullLabel || t('handoffPullAction') }}</span>
        </DfButton>
        <DfButton
          v-if="row.local && !legacyMode"
          size="xs"
          :variant="row.status === 'local_newer' || row.status === 'local_only' ? 'primary' : 'default'"
          :loading="busyId === `push:${row.sync_id}`"
          :disabled="Boolean(busyId)"
          @click="emit('push', row)"
        >
          <ArrowUpFromLine class="h-3.5 w-3.5" />
          <span>{{ pushLabel || t('handoffPushAction') }}</span>
        </DfButton>
      </div>
    </div>
  </div>
</template>
