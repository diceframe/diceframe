<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { RulesetCombatSpell, RulesetCombatTarget } from '@/api/types'
import { useLocale } from '@/composables/useLocale'
import { combatCopy } from '../combatCopy'
import { localizedTerm } from '../combatSupport'
import type { TeleportCast } from './useTeleportCast'

/**
 * Teleport card controls (S0-MV S3-FE): destination, companions and the
 * failed-arrival warning.  Grid destination/companion cells are picked on the
 * board; this panel only renders what the server projected and arms which
 * picker the next board click belongs to.  Theater keeps the distance input.
 */
const props = defineProps<{
  spell: RulesetCombatSpell | null | undefined
  grid: boolean
  teleport: TeleportCast
  targets: RulesetCombatTarget[]
  previewError?: string
  previewPending?: boolean
}>()
const { locale } = useLocale()
const copy = computed(() => combatCopy(locale.value))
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
  return copy.value.teleportFailedArrival(
    String(failed.damage || ''), localizedTerm(failed.damage_type, locale.value),
  )
})
const distance = computed({
  get: () => props.teleport.distance,
  set: (value: number | string) => props.teleport.setDistance(value),
})
const distanceHint = computed(() => copy.value.teleportDistanceHint(
  Math.max(0, Number(props.spell?.range_base ?? props.spell?.range ?? 0) || 0),
))

watch(
  [() => props.spell?.spell_ref, addableCandidates],
  () => {
    if (!addableCandidates.value.includes(selectedCandidate.value)) selectedCandidate.value = ''
  },
)
</script>

<template>
  <div v-if="teleport.isTeleport" class="teleport-controls" data-testid="combat-teleport-controls">
    <template v-if="grid">
      <div class="teleport-row" data-testid="teleport-destination-row">
        <span class="teleport-label">{{ copy.teleportDestination }}</span>
        <template v-if="teleport.usableCell">
          <code data-testid="teleport-destination">{{ teleport.usableCell.x }}, {{ teleport.usableCell.y }}</code>
          <button type="button" data-testid="teleport-clear" @click="teleport.clearCell()">{{ copy.teleportClear }}</button>
        </template>
        <span v-else class="teleport-hint">{{ copy.teleportPickHint }}</span>
      </div>
      <p v-if="teleport.armed !== 'caster'" class="teleport-hint" data-testid="teleport-arm-hint">
        {{ copy.teleportArming(nameOf(teleport.armed)) }}
        <button type="button" data-testid="teleport-arm-cancel" @click="teleport.armCaster()">{{ copy.cancel }}</button>
      </p>
    </template>
    <template v-else>
      <label>{{ copy.teleportDistance }}
        <input v-model.number="distance" type="number" step="5" data-testid="teleport-distance-input" />
      </label>
      <p class="teleport-hint">{{ distanceHint }}</p>
    </template>

    <div v-if="spell?.companions" class="teleport-companions" data-testid="teleport-companions">
      <div v-if="canAdd" class="teleport-row">
        <select v-model="selectedCandidate" :aria-label="copy.teleportCompanion" data-testid="teleport-companion-select">
          <option value="" disabled>{{ copy.teleportCompanionPlaceholder }}</option>
          <option v-for="actorId in addableCandidates" :key="actorId" :value="actorId">{{ nameOf(actorId) }}</option>
        </select>
        <button type="button" data-testid="teleport-add-companion" :disabled="!selectedCandidate" @click="addCompanion">
          {{ copy.teleportAddCompanion }}
        </button>
      </div>
      <p v-else-if="!teleport.usablePassengers.length" class="teleport-hint" data-testid="teleport-no-companion">
        {{ copy.teleportNoCompanion }}
      </p>
      <div
        v-for="passenger in teleport.usablePassengers"
        :key="passenger.actorId"
        class="teleport-row teleport-passenger"
        data-testid="teleport-passenger"
        :data-passenger="passenger.actorId"
      >
        <span>{{ nameOf(passenger.actorId) }}</span>
        <template v-if="grid">
          <code v-if="passenger.cell" data-testid="teleport-passenger-cell">{{ passenger.cell.x }}, {{ passenger.cell.y }}</code>
          <span v-else class="teleport-hint" data-testid="teleport-passenger-pending">{{ copy.teleportCompanionPending }}</span>
          <button
            type="button"
            data-testid="teleport-pick-passenger-cell"
            @click="teleport.armPassenger(passenger.actorId)"
          >{{ copy.teleportPickCompanionCell }}</button>
        </template>
        <button
          type="button"
          data-testid="teleport-remove-passenger"
          @click="teleport.removePassenger(passenger.actorId)"
        >{{ copy.teleportRemove }}</button>
      </div>
    </div>

    <p v-if="grid && spell?.failed_arrival" class="teleport-warning" data-testid="teleport-failed-arrival">{{ failedText }}</p>
    <p v-if="previewPending" class="teleport-hint" role="status">…</p>
    <p v-if="previewError" class="teleport-error" role="alert" data-testid="teleport-preview-error">{{ previewError }}</p>
  </div>
</template>

<style scoped>
.teleport-controls { display: flex; flex-direction: column; gap: 6px; }
.teleport-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.teleport-label { font-weight: 600; }
.teleport-hint { margin: 0; color: rgb(205 215 225 / 80%); }
.teleport-warning { margin: 0; color: rgb(255 183 120); }
.teleport-error { margin: 0; color: rgb(255 130 130); }
</style>
