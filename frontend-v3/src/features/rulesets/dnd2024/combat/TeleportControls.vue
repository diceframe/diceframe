<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import { localizeCombatTerm } from './combatSupport'
import type { TeleportCast } from './useTeleportCast'
import type { RulesetCombatActor, RulesetCombatSpell } from '@/features/rulesets/contracts/playContract'

/**
 * Teleport card controls (S0-MV S3-FE): destination, companions and the
 * failed-arrival warning. Grid destination/companion cells are picked on the
 * board; this panel only renders what the server projected and arms which
 * picker the next board click belongs to. Theater keeps the distance input.
 */
const props = defineProps<{
  spell: RulesetCombatSpell | null | undefined
  grid: boolean
  teleport: TeleportCast
  targets: RulesetCombatActor[]
  previewError?: string
  previewPending?: boolean
}>()

const { t } = useAppLocale()
const selectedCandidate = ref('')

const companionLimit = computed(() => Math.max(0, Number(props.spell?.companions?.max ?? 0) || 0))
const addableCandidates = computed(() => {
  const chosen = new Set(props.teleport.usablePassengers.map(item => item.actorId))
  return props.teleport.candidates.filter(id => !chosen.has(id))
})
const canAdd = computed(() => (
  addableCandidates.value.length > 0
  && props.teleport.usablePassengers.length < companionLimit.value
))

function nameOf(actorId: string): string {
  const hit = props.targets.find(target => target.actor_id === actorId)
  return String(hit?.name || actorId)
}

function addCompanion(): void {
  if (!selectedCandidate.value) return
  props.teleport.addPassenger(selectedCandidate.value)
  selectedCandidate.value = ''
}

const failedText = computed(() => {
  const failed = props.spell?.failed_arrival
  if (!failed) return ''
  return t('combatTeleportFailedArrival', {
    damage: String(failed.damage || ''),
    type: localizeCombatTerm(failed.damage_type, t),
  })
})
const distance = computed({
  get: () => props.teleport.distance,
  set: (value: number | string) => props.teleport.setDistance(value),
})
const distanceHint = computed(() => t('combatTeleportDistanceHint', {
  range: Math.max(0, Number(props.spell?.range_base ?? props.spell?.range ?? 0) || 0),
}))

watch(
  [() => props.spell?.spell_ref, addableCandidates],
  () => {
    if (!addableCandidates.value.includes(selectedCandidate.value)) selectedCandidate.value = ''
  },
)
</script>

<template>
  <div
    v-if="teleport.isTeleport"
    class="space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 p-2.5 text-xs"
    data-testid="combat-teleport-controls"
  >
    <template v-if="grid">
      <div class="flex flex-wrap items-center gap-2" data-testid="teleport-destination-row">
        <span class="font-semibold text-[var(--text-secondary)]">{{ t('combatTeleportDestination') }}</span>
        <template v-if="teleport.usableCell">
          <code class="font-mono text-[var(--accent-strong)]" data-testid="teleport-destination">
            {{ teleport.usableCell.x }}, {{ teleport.usableCell.y }}
          </code>
          <button
            type="button"
            class="h-6 px-2 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
            data-testid="teleport-clear"
            @click="teleport.clearCell()"
          >
            {{ t('combatTeleportClear') }}
          </button>
        </template>
        <span v-else class="text-[var(--text-muted)]">{{ t('combatTeleportPickHint') }}</span>
      </div>
      <p v-if="teleport.armed !== 'caster'" class="text-[var(--accent-strong)]" data-testid="teleport-arm-hint">
        {{ t('combatTeleportArming', { name: nameOf(teleport.armed) }) }}
        <button
          type="button"
          class="ml-1 underline text-[var(--text-secondary)] cursor-pointer"
          data-testid="teleport-arm-cancel"
          @click="teleport.armCaster()"
        >
          {{ t('cancel') }}
        </button>
      </p>
    </template>
    <template v-else>
      <label class="flex flex-wrap items-center gap-2">
        <span class="text-[var(--text-secondary)]">{{ t('combatSpellTeleportDist') }}</span>
        <input
          v-model.number="distance"
          type="number"
          step="5"
          class="w-20 h-7 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono text-xs text-[var(--text-primary)]"
          data-testid="teleport-distance-input"
        >
      </label>
      <p class="text-[var(--text-muted)]" data-testid="teleport-distance-hint">{{ distanceHint }}</p>
    </template>

    <div v-if="spell?.companions" class="space-y-1.5" data-testid="teleport-companions">
      <div v-if="canAdd" class="flex flex-wrap items-center gap-1.5">
        <select
          v-model="selectedCandidate"
          class="h-7 flex-1 min-w-[120px] rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs text-[var(--text-primary)]"
          :aria-label="t('combatTeleportCompanion')"
          data-testid="teleport-companion-select"
        >
          <option value="" disabled>{{ t('combatTeleportCompanionPlaceholder') }}</option>
          <option v-for="actorId in addableCandidates" :key="actorId" :value="actorId">
            {{ nameOf(actorId) }}
          </option>
        </select>
        <button
          type="button"
          class="h-7 px-2 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] text-[var(--text-secondary)] disabled:opacity-40 cursor-pointer"
          data-testid="teleport-add-companion"
          :disabled="!selectedCandidate"
          @click="addCompanion"
        >
          {{ t('combatTeleportAddCompanion') }}
        </button>
      </div>
      <p v-else-if="!teleport.usablePassengers.length" class="text-[var(--text-muted)]" data-testid="teleport-no-companion">
        {{ t('combatTeleportNoCompanion') }}
      </p>
      <div
        v-for="passenger in teleport.usablePassengers"
        :key="passenger.actorId"
        class="flex flex-wrap items-center gap-1.5"
        data-testid="teleport-passenger"
        :data-passenger="passenger.actorId"
      >
        <span class="text-[var(--text-secondary)]">{{ nameOf(passenger.actorId) }}</span>
        <template v-if="grid">
          <code v-if="passenger.cell" class="font-mono text-[var(--accent-strong)]" data-testid="teleport-passenger-cell">
            {{ passenger.cell.x }}, {{ passenger.cell.y }}
          </code>
          <span v-else class="text-[var(--text-muted)]" data-testid="teleport-passenger-pending">
            {{ t('combatTeleportCompanionPending') }}
          </span>
          <button
            type="button"
            class="h-6 px-2 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] text-[var(--text-secondary)] cursor-pointer"
            data-testid="teleport-pick-passenger-cell"
            @click="teleport.armPassenger(passenger.actorId)"
          >
            {{ t('combatTeleportPickCompanionCell') }}
          </button>
        </template>
        <button
          type="button"
          class="h-6 px-2 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer"
          data-testid="teleport-remove-passenger"
          @click="teleport.removePassenger(passenger.actorId)"
        >
          {{ t('combatTeleportRemove') }}
        </button>
      </div>
    </div>

    <p v-if="grid && spell?.failed_arrival" class="text-[var(--warning)]" data-testid="teleport-failed-arrival">
      {{ failedText }}
    </p>
    <p v-if="previewPending" class="text-[var(--text-muted)]" role="status">…</p>
    <p v-if="previewError" class="text-[var(--danger)]" role="alert" data-testid="teleport-preview-error">
      {{ previewError }}
    </p>
  </div>
</template>

<style scoped>
</style>
