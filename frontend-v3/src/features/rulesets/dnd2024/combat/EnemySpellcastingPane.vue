<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Wand2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import SpellPlacementPanel from './SpellPlacementPanel.vue'
import { tokenAnchor, UNTURNED_AREA_SHAPES, type BattleToken } from './battleView'
import { formatSpellBlockedReason, localizeCombatTerm } from './combatSupport'
import { aimDegrees } from './spellAim'
import { fallbackAnchorName } from './spellPayload'
import type { GridCombat, PlaceableArea } from './useGridCombat'
import type {
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetEnemySpellcastingAction,
  RulesetEnemySpellcastingSpell,
} from '@/features/rulesets/contracts/playContract'

const props = defineProps<{
  action: RulesetCombatAction
  currentActor: RulesetCombatActor | null
  tokens: BattleToken[]
  grid: GridCombat
  busy?: boolean
}>()

const emit = defineEmits<{
  stage: [payload: JsonRecord]
  'placeable-change': [value: PlaceableArea | null]
}>()

const { t } = useAppLocale()
const selectedSpellRef = ref('')
const selectedTargets = ref<string[]>([''])
const selectedTargetCount = ref(1)
const selectedResistType = ref('')
const selectedDamageType = ref('')

const row = computed(() => props.action as unknown as RulesetEnemySpellcastingAction)
const spells = computed<RulesetEnemySpellcastingSpell[]>(() => row.value.spells || [])
const selectedSpell = computed(() => (
  spells.value.find(s => s.spell_ref === selectedSpellRef.value) || null
))
const selectedSpellKey = computed(() => selectedSpell.value?.spell_ref || '')
const unavailableSpells = computed(() => spells.value.filter(s => !s.available))

watch(spells, list => {
  const current = list.find(s => s.spell_ref === selectedSpellRef.value)
  if (!current || !current.available) {
    selectedSpellRef.value = (list.find(s => s.available) || list[0])?.spell_ref || ''
  }
}, { immediate: true })

const legalTargets = computed<RulesetCombatActor[]>(() => {
  const spell = selectedSpell.value
  const revive = spell?.mode === 'revive'
  const all = (row.value.targets || []).filter(actor => (revive || !actor.is_dead))
  if (!spell || !props.currentActor) return all
  if (spell.target_scope === 'self') {
    return all.filter(actor => actor.actor_id === props.currentActor?.actor_id)
  }
  const allied = (actor: RulesetCombatActor) => (
    actor.side && props.currentActor?.side
      ? actor.side === props.currentActor.side
      : actor.kind === props.currentActor?.kind
  )
  if (spell.mode === 'revive') {
    return all.filter(actor => allied(actor) && actor.kind === 'player' && actor.is_dead === true)
  }
  if (spell.target_side === 'ally') return all.filter(allied)
  if (spell.target_side === 'enemy') return all.filter(actor => !allied(actor))
  return all
})

const targetLimit = computed(() => Math.max(1, Number(selectedSpell.value?.target_count ?? 1)))

const spellNeedsTargets = computed(() => {
  const spell = selectedSpell.value
  if (!spell) return false
  if (spell.area_aim === 'angle') return false
  if (spell.mode === 'area' && props.grid.originPoint && !spell.chosen_subject) return false
  if (spell.target_scope === 'self') return false
  return legalTargets.value.length > 0
})

const aimValue = computed<number | null>(() => {
  const spell = selectedSpell.value
  if (spell?.area_aim !== 'angle') return null
  const aimId = selectedTargets.value.find(Boolean) || ''
  const aimed = props.tokens.find(tok => tok.id === aimId) || null
  const deg = aimDegrees(props.grid.aimFrom, props.grid.originPoint ?? tokenAnchor(aimed))
  if (deg !== null) return deg
  return props.grid.aimFrom === null ? 0 : null
})

const targetsValid = computed(() => {
  const spell = selectedSpell.value
  if (!spell || !spell.available) return false
  const ids = selectedTargets.value.filter(Boolean)
  if (ids.length > targetLimit.value) return false
  if (!spell.repeat_targets && new Set(ids).size !== ids.length) return false
  if (spellNeedsTargets.value && !ids.length) return false
  if (spell.area_aim === 'angle' && spell.chosen_subject) return false
  if (spell.area_aim === 'angle' && aimValue.value === null) return false
  if (spell.resist_choice?.length && !selectedResistType.value) return false
  if (spell.damage_type_choice?.length && !selectedDamageType.value) return false
  return true
})

const castPayload = computed<JsonRecord | null>(() => {
  const spell = selectedSpell.value
  if (!spell || !targetsValid.value) return null
  const ids = selectedTargets.value.filter(Boolean)
  const payload: JsonRecord = {
    type: 'spellcasting',
    actor_id: String(row.value.actor_id || ''),
    action_id: String(row.value.action_id || ''),
    spell_ref: spell.spell_ref,
  }
  if (spell.area_aim === 'angle') {
    payload.direction_deg = Number(aimValue.value)
  } else if (spell.mode === 'area' && props.grid.originPoint) {
    payload.area_origin = { x: props.grid.originPoint.x, y: props.grid.originPoint.y }
    if (spell.chosen_subject && ids.length) payload.target_ids = ids
  } else if (ids.length) {
    payload.target_ids = ids
  }
  if (spell.resist_choice?.length) payload.resist_type = selectedResistType.value
  if (spell.damage_type_choice?.length) payload.damage_type = selectedDamageType.value
  return payload
})

const placeable = computed<PlaceableArea | null>(() => {
  const spell = selectedSpell.value
  if (!spell || spell.mode !== 'area') return null
  const aim = spell.area_aim ?? 'point'
  const shape = String(spell.shape || '')
  if (aim !== 'angle' && (spell.origin_mode ?? 'center') !== 'center') return null
  if (aim !== 'angle' && !UNTURNED_AREA_SHAPES.has(shape)) return null
  return {
    shape,
    size_ft: Number(spell.size_ft || 0),
    length_ft: Number(spell.length_ft || 0),
    width_ft: Number(spell.width_ft || 0),
    origin_mode: spell.origin_mode,
    area_aim: aim,
    range_scope: null,
  }
})

function resetSelection(): void {
  const spell = selectedSpell.value
  selectedResistType.value = spell?.resist_choice?.[0] || ''
  selectedDamageType.value = spell?.damage_type_choice?.[0] || ''
  selectedTargetCount.value = 1
  selectedTargets.value = [legalTargets.value[0]?.actor_id || '']
}

// A new spell must never inherit the previous spell's grid origin/aim. This
// watcher is declared before the placeable watcher below so Vue flushes the
// clear before the new area (if any) is announced.
watch(selectedSpellKey, () => {
  props.grid.clearPlacement()
  resetSelection()
}, { immediate: true })

watch(placeable, value => emit('placeable-change', value), { immediate: true })

// Keep the user's chosen targets across state refreshes, but drop ids that
// are no longer legal (e.g. a target died).
watch(
  () => legalTargets.value.map(actor => actor.actor_id).join('|'),
  () => {
    const legal = new Set(legalTargets.value.map(actor => actor.actor_id))
    const next = selectedTargets.value.map(id => (id && !legal.has(id) ? '' : id))
    if (next.some((id, index) => id !== selectedTargets.value[index])) {
      selectedTargets.value = next
    }
  },
)

onBeforeUnmount(() => {
  props.grid.clearPlacement()
  emit('placeable-change', null)
})

const nameOf = (id: string) => props.tokens.find(tok => tok.id === id)?.name || id
const anchorName = computed(() => fallbackAnchorName(
  selectedSpell.value,
  selectedTargets.value,
  props.grid.originPoint,
  props.grid.canPlace && selectedSpell.value?.area_aim !== 'angle',
  nameOf,
))

const attackBonusText = computed(() => {
  const bonus = Number(row.value.attack_bonus)
  if (!Number.isFinite(bonus)) return ''
  return bonus >= 0 ? `+${bonus}` : String(bonus)
})

const headerText = computed(() => {
  const label = row.value.label || t('combatEnemySpellcastingLabel')
  if (row.value.save_dc !== undefined) {
    return t('combatEnemySpellcastingHeader', { name: label, dc: row.value.save_dc })
  }
  if (row.value.attack_bonus !== undefined) {
    return t('combatEnemySpellcastingAttackHeader', { name: label, bonus: attackBonusText.value })
  }
  return label
})

function frequencyText(spell: RulesetEnemySpellcastingSpell): string {
  if (!spell.usage) return t('combatEnemySpellcastingAtWill')
  return t('combatEnemySpellcastingRemaining', { count: spell.remaining ?? 0 })
}

function togglePlacement(): void {
  if (props.grid.placingOrigin) props.grid.clearPlacement()
  else props.grid.beginPlacement()
}

function stageSpell(): void {
  if (castPayload.value) emit('stage', castPayload.value)
}
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-3" data-testid="enemy-spellcasting-pane">
    <div class="text-xs font-semibold text-[var(--text-secondary)]">{{ headerText }}</div>

    <label class="block text-xs text-[var(--text-muted)] space-y-1">
      <span>{{ t('combatSpellLabel') }}</span>
      <DfSelect
        v-model="selectedSpellRef"
        size="xs"
        class="rounded-lg"
        data-testid="enemy-spellcasting-select"
      >
        <option
          v-for="s in spells"
          :key="s.spell_ref"
          :value="s.spell_ref"
          :disabled="!s.available"
        >
          {{ s.name }} {{ t('combatSpellLevelTag', { level: s.level }) }} · {{ frequencyText(s) }}
        </option>
      </DfSelect>
    </label>

    <div
      v-if="selectedSpell && !selectedSpell.available"
      class="text-[11px] text-[var(--text-muted)]"
      data-testid="enemy-spellcasting-blocked"
    >
      {{ formatSpellBlockedReason(selectedSpell.blocked_reason, t) }}
    </div>

    <!-- Unavailable Spells & Server Reasons (disabled options cannot be selected) -->
    <div
      v-if="unavailableSpells.length"
      class="pt-2 border-t border-[var(--border-subtle)] space-y-1"
      data-testid="enemy-spellcasting-unavailable"
    >
      <div class="text-[11px] font-semibold text-[var(--text-muted)]">{{ t('combatUnavailableSpells') }}</div>
      <div
        v-for="s in unavailableSpells"
        :key="s.spell_ref"
        class="text-[11px] flex flex-wrap justify-between gap-1 text-[var(--text-secondary)]"
        data-testid="enemy-spellcasting-unavailable-row"
      >
        <strong>{{ s.name }}</strong>
        <span class="text-[var(--text-muted)]">{{ formatSpellBlockedReason(s.blocked_reason, t) }}</span>
      </div>
    </div>

    <SpellPlacementPanel
      v-if="selectedSpell"
      v-model:targets="selectedTargets"
      v-model:target-count="selectedTargetCount"
      :can-place="grid.canPlace"
      :placing="grid.placingOrigin"
      :origin="grid.originPoint"
      :aim-mode="selectedSpell.area_aim === 'angle'"
      :aim-degrees="aimValue"
      :theater="Boolean(selectedSpell.mode === 'area' && !grid.isGrid)"
      :needs-chosen="Boolean(selectedSpell.chosen_subject)"
      :anchor-name="anchorName"
      :affected-names="[]"
      :preview-pending="false"
      :preview-error="''"
      preview-unavailable
      :target-limit="targetLimit"
      :repeat-targets="Boolean(selectedSpell.repeat_targets)"
      :needs-targets="spellNeedsTargets"
      :legal-targets="legalTargets"
      @toggle="togglePlacement"
      @clear="grid.clearPlacement()"
    />

    <label v-if="selectedSpell?.damage_type_choice?.length" class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)]">
      <span>{{ t('combatSpellDamageType') }}</span>
      <DfSelect
        v-model="selectedDamageType"
        size="xs"
        class="rounded"
        data-testid="enemy-spellcasting-damage-type"
      >
        <option v-for="dt in selectedSpell.damage_type_choice" :key="dt" :value="dt">
          {{ localizeCombatTerm(dt, t) }}
        </option>
      </DfSelect>
    </label>

    <label v-if="selectedSpell?.resist_choice?.length" class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)]">
      <span>{{ t('combatSpellResistType') }}</span>
      <DfSelect
        v-model="selectedResistType"
        size="xs"
        class="rounded"
        data-testid="enemy-spellcasting-resist"
      >
        <option v-for="rt in selectedSpell.resist_choice" :key="rt" :value="rt">
          {{ localizeCombatTerm(rt, t) }}
        </option>
      </DfSelect>
    </label>

    <DfButton
      size="xs"
      variant="primary"
      :disabled="!castPayload || busy"
      :loading="busy"
      data-testid="enemy-spellcasting-cast"
      @click="stageSpell"
    >
      <Wand2 class="h-3.5 w-3.5" />
      <span>{{ t('combatCastBtn') }}</span>
    </DfButton>
  </div>
</template>
