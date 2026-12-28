<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import SpellPlacementPanel from './SpellPlacementPanel.vue'
import { tokenAnchor, UNTURNED_AREA_SHAPES, type BattleToken, type GridCell } from './battleView'
import { localizeCombatTerm } from './combatSupport'
import { legendaryAliveTargets, legendaryTargetLabel } from './legendaryActionSupport'
import { aimDegrees } from './spellAim'
import { fallbackAnchorName } from './spellPayload'
import type { GridCombat, PlaceableArea } from './useGridCombat'
import type {
  RulesetCombatActor,
  RulesetCombatSpell,
  RulesetLegendaryActionRow,
} from '@/features/rulesets/contracts/playContract'

const props = withDefaults(defineProps<{
  option: RulesetLegendaryActionRow
  tokens?: BattleToken[]
  grid: GridCombat
  busy?: boolean
}>(), {
  tokens: () => [],
  busy: false,
})

const emit = defineEmits<{
  submit: [payload: JsonRecord]
  'placeable-change': [value: PlaceableArea | null]
}>()

const { t } = useAppLocale()
const attackTargetId = ref('')
const attackId = ref('')
const distanceInput = ref<string | number>('')
const selectedTargets = ref<string[]>([''])
const targetCount = ref(1)
const resistType = ref('')
const damageType = ref('')

const effectKind = computed(() => String(props.option.effect_kind || ''))
const aliveTargets = computed<RulesetCombatActor[]>(() => (
  legendaryAliveTargets(props.option.targets)
))

const spellLegalTargets = computed<RulesetCombatActor[]>(() => {
  const row = props.option
  if (effectKind.value !== 'spellcasting' || row.target_scope === 'self') return []
  const casterKind = String(row.actor_id || '').split(':')[0]
  const allied = (actor: RulesetCombatActor) => (
    actor.side ? actor.side === (casterKind === 'enemy' ? 'enemy' : 'party') : actor.kind === casterKind
  )
  const base = row.mode === 'revive'
    ? (row.targets || []).filter(actor => actor.is_dead === true && actor.kind === 'player' && allied(actor))
    : legendaryAliveTargets(row.targets)
  if (row.target_side === 'ally') return base.filter(allied)
  if (row.target_side === 'enemy') return base.filter(actor => !allied(actor))
  return base
})

const legalTargets = computed<RulesetCombatActor[]>(() => {
  if (effectKind.value === 'attack' || effectKind.value === 'save_action') return aliveTargets.value
  if (effectKind.value === 'spellcasting') return spellLegalTargets.value
  return []
})

const targetLimit = computed(() => {
  const row = props.option
  if (effectKind.value === 'save_action') {
    return row.area ? Math.max(1, Number(row.max_targets ?? 1)) : 1
  }
  if (effectKind.value === 'spellcasting' && row.target_scope !== 'self') {
    return Math.max(1, Number(row.target_count ?? 1))
  }
  return 1
})

const spellNeedsTargets = computed(() => {
  const row = props.option
  if (effectKind.value !== 'spellcasting') return false
  if (row.area_aim === 'angle') return false
  if (row.mode === 'area' && props.grid.originPoint && !row.chosen_subject) return false
  if (row.target_scope === 'self') return false
  return spellLegalTargets.value.length > 0
})

const panelNeedsTargets = computed(() => {
  if (effectKind.value === 'save_action') return legalTargets.value.length > 0
  return spellNeedsTargets.value
})

const targetSelectOptions = computed(() => legalTargets.value.map(actor => ({
  value: actor.actor_id,
  label: legendaryTargetLabel(actor),
})))

const aimValue = computed<number | null>(() => {
  const row = props.option
  if (row.area_aim !== 'angle') return null
  const aimId = selectedTargets.value.find(Boolean) || ''
  const aimed = props.tokens.find(tok => tok.id === aimId) || null
  const from = props.grid.aimFrom ?? null
  const deg = aimDegrees(from, props.grid.originPoint ?? tokenAnchor(aimed))
  if (deg !== null) return deg
  return from === null ? 0 : null
})

const nameOf = (id: string) => props.tokens.find(tok => tok.id === id)?.name || id
const anchorName = computed(() => fallbackAnchorName(
  props.option as unknown as RulesetCombatSpell,
  selectedTargets.value,
  props.grid.originPoint,
  Boolean(effectKind.value === 'spellcasting' && props.grid.canPlace && props.option.area_aim !== 'angle'),
  nameOf,
))

const spellPlaceable = computed<PlaceableArea | null>(() => {
  const row = props.option
  if (effectKind.value !== 'spellcasting' || row.mode !== 'area') return null
  const aim = (row.area_aim ?? 'point') as 'point' | 'angle'
  const shape = String(row.shape || '')
  if (aim !== 'angle' && (row.origin_mode ?? 'center') !== 'center') return null
  if (aim !== 'angle' && !UNTURNED_AREA_SHAPES.has(shape)) return null
  return {
    shape,
    size_ft: Number(row.size_ft || 0),
    length_ft: Number(row.length_ft || 0),
    width_ft: Number(row.width_ft || 0),
    origin_mode: row.origin_mode,
    area_aim: aim,
    range_scope: null,
    actor_id: String(row.actor_id || ''),
  }
})

const cellPlaceable = computed<PlaceableArea | null>(() => {
  if (!props.option.displacement || !props.grid.isGrid) return null
  if (effectKind.value !== 'attack' && effectKind.value !== 'spellcasting') return null
  return { shape: 'cell', cell_only: true }
})

const activePlaceable = computed<PlaceableArea | null>(() => (
  spellPlaceable.value || cellPlaceable.value
))

const pickedCell = computed<GridCell | null>(() => {
  if (!cellPlaceable.value) return null
  const point = props.grid.originPoint
  if (!point) return null
  return { x: Math.floor(point.x), y: Math.floor(point.y) }
})

const selectedPayload = computed<JsonRecord | null>(() => {
  const row = props.option
  if (!row.available) return null
  const base: JsonRecord = {
    type: 'legendary_action',
    window_id: row.window_id,
    actor_id: row.actor_id,
    option_id: row.option_id,
  }
  if (effectKind.value === 'attack') {
    const attackIds = (row.attack_ids || []).map(String)
    const chosenAttack = String(attackId.value || attackIds[0] || '')
    if (!attackIds.includes(chosenAttack)) return null
    if (!legalTargets.value.some(actor => actor.actor_id === attackTargetId.value)) return null
    const payload: JsonRecord = {
      ...base, attack_id: chosenAttack, target_id: attackTargetId.value,
    }
    if (row.displacement) {
      if (props.grid.isGrid) {
        if (!pickedCell.value) return null
        payload.target_cell = { x: pickedCell.value.x, y: pickedCell.value.y }
      } else {
        const raw = distanceInput.value
        if (raw === '' || raw === null || raw === undefined) return null
        const value = Number(raw)
        if (!Number.isFinite(value) || !Number.isInteger(value)) return null
        payload[row.displacement.kind === 'teleport' ? 'teleport_distance' : 'distance'] = value
      }
    }
    return payload
  }
  if (effectKind.value === 'save_action') {
    const ids = selectedTargets.value.slice(0, targetLimit.value).filter(Boolean)
    if (!ids.length || new Set(ids).size !== ids.length) return null
    return { ...base, target_ids: ids }
  }
  if (effectKind.value === 'spellcasting') {
    const ids = selectedTargets.value.slice(0, targetLimit.value).filter(Boolean)
    if (row.target_scope !== 'self') {
      if (!row.repeat_targets && new Set(ids).size !== ids.length) return null
      if (spellNeedsTargets.value && !ids.length) return null
    }
    if (row.area_aim === 'angle' && row.chosen_subject) return null
    if (row.area_aim === 'angle' && aimValue.value === null) return null
    if ((row.resist_choice?.length || 0) > 0 && !resistType.value) return null
    if ((row.damage_type_choice?.length || 0) > 0 && !damageType.value) return null
    const payload: JsonRecord = { ...base }
    if (row.area_aim === 'angle') {
      payload.direction_deg = Number(aimValue.value)
    } else if (row.mode === 'area' && props.grid.originPoint) {
      payload.area_origin = { x: props.grid.originPoint.x, y: props.grid.originPoint.y }
      if (row.chosen_subject && ids.length) payload.target_ids = ids
    } else if (ids.length) {
      payload.target_ids = ids
    }
    if (row.resist_choice?.length) payload.resist_type = resistType.value
    if (row.damage_type_choice?.length) payload.damage_type = damageType.value
    if (row.displacement) {
      if (props.grid.isGrid) {
        if (!pickedCell.value) return null
        payload.target_cell = { x: pickedCell.value.x, y: pickedCell.value.y }
      } else {
        const raw = distanceInput.value
        if (raw === '' || raw === null || raw === undefined) return null
        const value = Number(raw)
        if (!Number.isFinite(value) || !Number.isInteger(value)) return null
        payload[row.displacement.kind === 'teleport' ? 'teleport_distance' : 'distance'] = value
      }
    }
    return payload
  }
  return null
})

function resetForm(): void {
  const first = legalTargets.value[0]?.actor_id || ''
  attackTargetId.value = effectKind.value === 'attack' ? first : ''
  attackId.value = String(props.option.attack_ids?.[0] || '')
  distanceInput.value = ''
  selectedTargets.value = [first]
  targetCount.value = 1
  resistType.value = String(props.option.resist_choice?.[0] || '')
  damageType.value = String(props.option.damage_type_choice?.[0] || '')
}

function attackIdOptions() {
  return (props.option.attack_ids || []).map(id => ({
    value: String(id),
    label: String(props.option.attack_names?.[String(id)] || id),
  }))
}

function resistOptions() {
  return (props.option.resist_choice || []).map(term => ({
    value: String(term),
    label: localizeCombatTerm(term, t),
  }))
}

function damageTypeOptions() {
  return (props.option.damage_type_choice || []).map(term => ({
    value: String(term),
    label: localizeCombatTerm(term, t),
  }))
}

function distanceLabel(): string {
  return props.option.displacement?.kind === 'teleport'
    ? t('combatLegendaryTeleportDistance')
    : t('combatLegendaryDistance')
}

function distanceHint(): string {
  const displacement = props.option.displacement
  if (!displacement) return ''
  const scope = displacement.kind === 'teleport'
    ? t('combatLegendaryTeleportHint', { max: Number(displacement.up_to_ft ?? 0) })
    : t('combatLegendaryHalfSpeedHint')
  return `${scope} ${t('combatLegendaryDistanceHint')}`
}

function togglePlacement(): void {
  if (props.grid.placingOrigin) props.grid.clearPlacement()
  else props.grid.beginPlacement()
}

function submitSelected(): void {
  if (!selectedPayload.value || props.busy) return
  emit('submit', selectedPayload.value)
}

watch(activePlaceable, (value) => {
  props.grid.clearPlacement()
  emit('placeable-change', value ?? null)
}, { immediate: true })

watch(
  () => legalTargets.value.map(actor => actor.actor_id).join('|'),
  () => {
    const legal = new Set(legalTargets.value.map(actor => actor.actor_id))
    if (effectKind.value === 'attack') {
      if (!legal.has(attackTargetId.value)) {
        attackTargetId.value = legalTargets.value[0]?.actor_id || ''
      }
      return
    }
    const next = selectedTargets.value.map(id => (id && !legal.has(id) ? '' : id))
    if (next.some((id, index) => id !== selectedTargets.value[index])) {
      selectedTargets.value = next
    }
  },
)

watch(targetLimit, (limit) => {
  if (targetCount.value > limit) targetCount.value = limit
  if (selectedTargets.value.length > limit) selectedTargets.value = selectedTargets.value.slice(0, limit)
})

resetForm()
</script>

<template>
  <div
    class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 p-2.5 space-y-2"
    data-testid="legendary-option-form"
    :data-option-id="option.option_id"
  >
    <template v-if="effectKind === 'attack'">
      <DfField v-if="(option.attack_ids || []).length > 1" :label="t('combatLegendaryAttack')" class="space-y-1">
        <DfSelect
          v-model="attackId"
          size="xs"
          :options="attackIdOptions()"
          data-testid="legendary-attack"
        />
      </DfField>
      <DfField :label="t('combatLegendaryTarget')" class="space-y-1">
        <DfSelect
          v-model="attackTargetId"
          size="xs"
          :options="targetSelectOptions"
          :disabled="!legalTargets.length"
          data-testid="legendary-target"
        />
      </DfField>
    </template>

    <template v-else-if="effectKind === 'save_action' || effectKind === 'spellcasting'">
      <div
        v-if="effectKind === 'spellcasting' && option.spell"
        class="text-[11px] text-[var(--text-muted)]"
        data-testid="legendary-spell"
      >
        {{ t('combatLegendarySpell') }}: {{ option.name || option.spell }}
      </div>
      <SpellPlacementPanel
        v-model:targets="selectedTargets"
        v-model:target-count="targetCount"
        :can-place="effectKind === 'spellcasting' && grid.canPlace"
        :placing="effectKind === 'spellcasting' && grid.placingOrigin"
        :origin="effectKind === 'spellcasting' ? grid.originPoint : null"
        :aim-mode="effectKind === 'spellcasting' && option.area_aim === 'angle'"
        :aim-degrees="aimValue"
        :theater="Boolean(effectKind === 'spellcasting' && option.mode === 'area' && !grid.isGrid)"
        :needs-chosen="Boolean(effectKind === 'spellcasting' && option.chosen_subject)"
        :anchor-name="effectKind === 'spellcasting' ? anchorName : ''"
        :affected-names="[]"
        :preview-pending="false"
        :preview-error="''"
        preview-unavailable
        :target-limit="targetLimit"
        :repeat-targets="Boolean(effectKind === 'spellcasting' && option.repeat_targets)"
        :needs-targets="panelNeedsTargets"
        :legal-targets="legalTargets"
        @toggle="togglePlacement"
        @clear="grid.clearPlacement()"
      />
      <label
        v-if="effectKind === 'spellcasting' && option.damage_type_choice?.length"
        class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)]"
      >
        <span>{{ t('combatSpellDamageType') }}</span>
        <DfSelect
          v-model="damageType"
          size="xs"
          :options="damageTypeOptions()"
          data-testid="legendary-damage-type"
        />
      </label>
      <label
        v-if="effectKind === 'spellcasting' && option.resist_choice?.length"
        class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)]"
      >
        <span>{{ t('combatSpellResistType') }}</span>
        <DfSelect
          v-model="resistType"
          size="xs"
          :options="resistOptions()"
          data-testid="legendary-resist"
        />
      </label>
    </template>

    <DfField
      v-if="option.displacement && (effectKind === 'attack' || effectKind === 'spellcasting')"
      :label="grid.isGrid ? t('combatLegendaryLanding') : distanceLabel()"
      :hint="grid.isGrid ? '' : distanceHint()"
      class="space-y-1"
    >
      <div v-if="grid.isGrid" class="flex flex-wrap items-center gap-2">
        <DfButton
          size="xs"
          :variant="grid.placingOrigin ? 'primary' : 'outline'"
          :disabled="busy"
          data-testid="legendary-pick-cell"
          @click="togglePlacement"
        >
          {{ grid.placingOrigin ? t('cancel') : t('combatLegendaryPickCell') }}
        </DfButton>
        <span
          v-if="pickedCell"
          class="text-xs font-mono text-[var(--accent-strong)]"
          data-testid="legendary-cell"
        >
          {{ t('combatLegendaryCell', { x: pickedCell.x, y: pickedCell.y }) }}
        </span>
        <DfButton
          v-if="grid.originPoint"
          size="xs"
          variant="ghost"
          data-testid="legendary-clear-cell"
          @click="grid.clearPlacement()"
        >
          {{ t('combatSpellPlaceClear') }}
        </DfButton>
      </div>
      <DfInput
        v-else
        v-model="distanceInput"
        type="number"
        step="5"
        class="h-8 text-xs"
        data-testid="legendary-distance"
      />
    </DfField>

    <DfButton
      size="xs"
      variant="primary"
      :disabled="!selectedPayload || busy"
      :loading="busy"
      data-testid="legendary-submit"
      @click="submitSelected"
    >
      {{ t('combatLegendaryUse') }}
    </DfButton>
  </div>
</template>

<style scoped>
</style>
