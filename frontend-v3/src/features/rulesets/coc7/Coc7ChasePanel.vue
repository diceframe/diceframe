<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertTriangle, Footprints, SkipForward } from 'lucide-vue-next'
import type { Coc7AvailableAction, Coc7ChaseLogEntry, Coc7ChaseParticipant, Coc7ChaseState } from '@/api/modules/coc7'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  chase: Coc7ChaseState
  activeUserId: string
  isGm: boolean
  readonly?: boolean
  busy?: boolean
}>()

const emit = defineEmits<{
  act: [action: string, payload: Record<string, unknown>]
}>()

const { t } = useAppLocale()
const chosenSteps = ref(1)

const slots = computed(() => Array.from({ length: Math.max(3, props.chase.track_length) + 1 }, (_, i) => i))

const orderedRunners = computed<Coc7ChaseParticipant[]>(() => {
  const order = props.chase.turn_order?.length
    ? props.chase.turn_order
    : Object.keys(props.chase.participants || {})
  return order
    .map(id => props.chase.participants?.[id])
    .filter((p): p is Coc7ChaseParticipant => Boolean(p))
})

const availableActions = computed<Coc7AvailableAction[]>(() => props.chase.available_actions || [])
const moveAction = computed(() => availableActions.value.find(a => a.action === 'chase_move') || null)
const passAction = computed(() => availableActions.value.find(a => a.action === 'chase_pass') || null)
const maxSteps = computed(() => Math.max(1, Number(moveAction.value?.max_steps || 1)))

watch(maxSteps, (limit) => {
  if (chosenSteps.value > limit) chosenSteps.value = limit
  if (chosenSteps.value < 1) chosenSteps.value = 1
})

function runnersAt(slot: number): Coc7ChaseParticipant[] {
  return orderedRunners.value.filter(p => p.position === slot)
}

function actorName(id?: string | null): string {
  if (!id) return '—'
  return props.chase.participants?.[id]?.name || id
}

function outcomeLabel(outcome: string): string {
  switch (outcome) {
    case 'quarry_escaped': return t('coc7ChaseOutcomeEscaped')
    case 'pursuer_caught': return t('coc7ChaseOutcomeCaught')
    case 'partial_escape': return t('coc7ChaseOutcomePartial')
    case 'ended_manually': return t('coc7ChaseOutcomeEnded')
    default: return t('coc7ChaseOutcomeOngoing')
  }
}

function statusLabel(status: string): string {
  if (status === 'escaped') return t('coc7ChaseStatusEscaped')
  if (status === 'caught') return t('coc7ChaseStatusCaught')
  return t('coc7ChaseStatusActive')
}

function formatChaseLog(entry: Coc7ChaseLogEntry): string {
  const name = actorName(entry.actor_id)
  if (entry.kind === 'pass') {
    return t('coc7ChaseLogPass', { actor: name })
  }
  if (entry.hazard) {
    return t(entry.hazard.passed ? 'coc7ChaseLogHazardPass' : 'coc7ChaseLogHazardFail', {
      actor: name,
      hazard: entry.hazard.label,
      roll: entry.hazard.roll,
      pos: entry.new_position,
    })
  }
  return t('coc7ChaseLogMove', {
    actor: name,
    from: entry.from_position ?? entry.new_position,
    to: entry.new_position,
    ap: entry.ap_spent ?? 1,
  })
}

const recentLogs = computed(() => [...(props.chase.log || [])].slice(-4).reverse())

function doMove() {
  if (!moveAction.value) return
  emit('act', 'chase_move', {
    actor_id: moveAction.value.actor_id,
    steps: Math.max(1, Math.min(maxSteps.value, Number(chosenSteps.value) || 1)),
  })
}
</script>

<template>
  <div class="space-y-3" data-testid="coc7-chase-panel">
    <!-- Track Visualization -->
    <div class="overflow-x-auto pb-1">
      <div class="flex items-stretch gap-1.5 min-w-max">
        <div
          v-for="slot in slots"
          :key="slot"
          class="w-20 shrink-0 rounded-xl border p-2 flex flex-col justify-between gap-1.5 text-[11px]"
          :class="[
            slot === chase.track_length
              ? 'border-[var(--success)]/50 bg-[var(--success-soft)]/40'
              : chase.hazards?.[String(slot)]
                ? 'border-[var(--warning)]/55 bg-[var(--warning-soft)]/35'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55',
          ]"
        >
          <div class="flex items-center justify-between gap-1 font-mono text-[10.5px] text-[var(--text-muted)]">
            <span>#{{ slot }}</span>
            <AlertTriangle v-if="chase.hazards?.[String(slot)]" class="h-3 w-3 text-[var(--warning)]" />
          </div>

          <div v-if="chase.hazards?.[String(slot)]" class="text-[10.5px] text-[var(--warning)] truncate" :title="chase.hazards[String(slot)].label">
            {{ chase.hazards[String(slot)].label }}
          </div>

          <div class="flex flex-col gap-1">
            <span
              v-for="r in runnersAt(slot)"
              :key="r.actor_id"
              class="px-1.5 py-0.5 rounded-md text-[10.5px] font-medium truncate border"
              :class="[
                chase.current_actor_id === r.actor_id && chase.active
                  ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
                  : r.role === 'quarry'
                    ? 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-primary)]'
                    : 'border-[var(--danger)]/40 bg-[var(--danger-soft)] text-[var(--danger)]',
              ]"
            >
              {{ r.name }}
            </span>
          </div>
        </div>
      </div>
    </div>

    <!-- Runners & Action Points -->
    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
      <div
        v-for="runner in orderedRunners"
        :key="runner.actor_id"
        class="rounded-xl border px-3 py-2 text-xs"
        :class="chase.current_actor_id === runner.actor_id && chase.active
          ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/80'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65'"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="font-semibold text-[var(--text-primary)] truncate">{{ runner.name }}</span>
          <DfBadge :variant="runner.role === 'quarry' ? 'accent' : 'danger'">
            {{ runner.role === 'quarry' ? t('coc7ChaseRoleQuarry') : t('coc7ChaseRolePursuer') }}
          </DfBadge>
        </div>
        <div class="mt-1 flex flex-wrap items-center gap-2 font-mono text-[11px] text-[var(--text-secondary)]">
          <span>{{ t('coc7ChaseSlotPos', { pos: runner.position, total: chase.track_length }) }}</span>
          <span v-if="runner.action_points !== undefined">
            {{ t('coc7ChaseApBadge', { ap: runner.action_points, max: runner.max_action_points ?? runner.action_points }) }}
          </span>
          <DfBadge
            v-if="runner.status !== 'active'"
            :variant="runner.status === 'escaped' ? 'success' : 'danger'"
          >
            {{ statusLabel(runner.status) }}
          </DfBadge>
        </div>
      </div>
    </div>

    <!-- Turn Actions -->
    <div
      v-if="chase.active && availableActions.length && !readonly"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 flex flex-wrap items-center gap-2"
      data-testid="coc7-chase-actions"
    >
      <div v-if="moveAction" class="w-28">
        <DfSelect v-model.number="chosenSteps" size="xs" :aria-label="t('coc7ChaseStepCountLabel')">
          <option v-for="step in maxSteps" :key="step" :value="step">
            {{ t('coc7ChaseStepsOption', { steps: step }) }}
          </option>
        </DfSelect>
      </div>
      <DfButton
        v-if="moveAction"
        size="xs"
        variant="primary"
        :disabled="busy"
        data-testid="coc7-action-chase-move"
        @click="doMove"
      >
        <Footprints class="h-3.5 w-3.5" />
        <span>{{ t('coc7ActionChaseMove', { steps: chosenSteps }) }}</span>
      </DfButton>
      <DfButton
        v-if="passAction"
        size="xs"
        variant="outline"
        :disabled="busy"
        data-testid="coc7-action-chase-pass"
        @click="emit('act', 'chase_pass', { actor_id: passAction.actor_id })"
      >
        <SkipForward class="h-3.5 w-3.5" />
        <span>{{ t('coc7ActionChasePass') }}</span>
      </DfButton>
    </div>

    <DfAlert v-else-if="chase.active" variant="info">
      {{ t('coc7WaitingForActor', { actor: actorName(chase.current_actor_id) }) }}
    </DfAlert>

    <DfAlert v-else :variant="chase.outcome === 'quarry_escaped' ? 'success' : 'warning'">
      {{ outcomeLabel(chase.outcome) }}
    </DfAlert>

    <!-- Recent Chase Log -->
    <div v-if="recentLogs.length" class="space-y-1 text-xs md:pr-14" data-testid="coc7-chase-log">
      <div
        v-for="(entry, idx) in recentLogs"
        :key="idx"
        class="rounded-lg bg-[var(--bg-surface-2)]/55 px-2.5 py-1.5 text-[var(--text-secondary)] flex items-baseline gap-2"
      >
        <span v-if="entry.round" class="font-mono text-[10.5px] text-[var(--accent-strong)]/90 shrink-0">R{{ entry.round }}</span>
        <span class="min-w-0">{{ formatChaseLog(entry) }}</span>
      </div>
    </div>
  </div>
</template>
