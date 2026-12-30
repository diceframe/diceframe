<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Wand2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { rulesetGameplayApi, type JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import CastOriginSelect from './CastOriginSelect.vue'
import FieldSpellText from '../field/FieldSpellText.vue'
import SpellChoiceSelect from './SpellChoiceSelect.vue'
import SpellPlacementPanel from './SpellPlacementPanel.vue'
import SummonControls from './SummonControls.vue'
import TeleportControls from './TeleportControls.vue'
import { tokenAnchor, type BattleToken } from './battleView'
import { formatCombatError, formatSpellBlockedReason } from './combatSupport'
import { aimDegrees } from './spellAim'
import { buildCastPayload, fallbackAnchorName, remainsCountLimit, remainsTargetKind } from './spellPayload'
import type { GridCombat } from './useGridCombat'
import { useSpellPreview } from './useSpellPreview'
import { useTeleportCast, type TeleportCast } from './useTeleportCast'
import { useRemainsTargets } from './useRemainsTargets'
import WishBranchControls from '../wish/WishBranchControls.vue'
import RemoveConditionSelect from '../removal/RemoveConditionSelect.vue'
import { removeConditionSelectionValid } from '../removal/removalCondition'
import { buildCombatWishPayload, initialWishBranchState, isWishDuplicate } from '@/features/rulesets/dnd2024/wish/wishContract'
import type { WishBranchState } from '@/features/rulesets/dnd2024/wish/wishContract'
import type { RulesetCombatAction, RulesetCombatActor, RulesetCombatSpell, RulesetSceneObject } from '@/features/rulesets/contracts/playContract'

const props = defineProps<{
  gameKey: string
  stateVersion: number
  spellAction: RulesetCombatAction | null
  currentActor: RulesetCombatActor | null
  tokens: BattleToken[]
  grid: GridCombat
  teleport?: TeleportCast
  sceneObjects?: RulesetSceneObject[]
  busy?: boolean
}>()

const selectedSpellRef = defineModel<string>('spellRef', { required: true })
const castOriginId = defineModel<string>('castOriginId', { required: true })

const emit = defineEmits<{
  stage: [payload: JsonRecord]
  'preview-affected': [ids: string[]]
}>()

const { t } = useAppLocale()
const selectedSlot = ref(0)
const selectedTargets = ref<string[]>([''])
const selectedTargetCount = ref(1)
const selectedResistType = ref('')
const selectedDamageType = ref('')
const removeCondition = ref('')
const selectedSummonForm = ref('')
const selectedSummonCreatureType = ref('')
const declareLuck = ref(false)
const declareMaximize = ref(false)
const declarationLabel = ref('')
const wishState = ref<WishBranchState>(initialWishBranchState())

const spells = computed<RulesetCombatSpell[]>(() => props.spellAction?.spells || [])
const unavailableSpells = computed(() => (
  (props.spellAction?.unavailable_spells || []).filter(s => s.blocked_reason)
))
const selectedSpell = computed(() => (
  spells.value.find(s => s.spell_ref === selectedSpellRef.value) || spells.value[0] || null
))
const isWish = computed(() => Boolean(selectedSpell.value?.branches?.length))
const isWishDuplicateBranch = computed(() => (
  isWish.value && isWishDuplicate(selectedSpell.value?.branches, wishState.value.branch)
))
const replicateRow = computed(() => {
  if (!isWishDuplicateBranch.value) return null
  return (selectedSpell.value?.replicate_options || [])
    .find(row => row.spell_ref === wishState.value.replicateRef) || null
})
const effectiveSpell = computed<RulesetCombatSpell | null>(() => (
  isWishDuplicateBranch.value ? replicateRow.value : selectedSpell.value
))
const ownTeleport = useTeleportCast({
  spell: effectiveSpell,
  originActorId: castOriginId,
  grid: computed(() => props.grid.isGrid),
  rangeBase: computed(() => Number(effectiveSpell.value?.range_base ?? effectiveSpell.value?.range ?? 0)),
})
const tp = computed<TeleportCast>(() => props.teleport ?? ownTeleport)

const { isRemainsSpell, remainsObjectTargets, remainsKind } = useRemainsTargets({
  spell: () => effectiveSpell.value,
  sceneObjects: () => props.sceneObjects,
  targets: () => props.spellAction?.targets || [],
  selectedTargets,
  t,
})

const effectiveSlotLevel = computed(() => (isWishDuplicateBranch.value ? Number(effectiveSpell.value?.level ?? 0) : Number(selectedSlot.value)))
const spellTargetLimit = computed(() => {
  const spell = effectiveSpell.value
  if (isRemainsSpell.value && spell) {
    const limit = remainsCountLimit(spell, remainsKind.value || 'animate', effectiveSlotLevel.value)
    return Math.max(1, limit)
  }
  const base = Math.max(1, Number(spell?.target_count ?? 1))
  const upcast = Math.max(0, Number(spell?.upcast_target_count ?? 0))
  const slot = effectiveSlotLevel.value
  const level = Number(spell?.level ?? 0)
  return base + upcast * Math.max(0, slot - level)
})

const legalTargets = computed<RulesetCombatActor[]>(() => {
  const all = props.spellAction?.targets || []
  const spell = effectiveSpell.value
  if (!spell) return all
  if (spell.mode === 'preserve') return remainsObjectTargets.value
  if (!props.currentActor) return all
  if (spell.mode === 'construct') {
    // S0-SUMMON S3: the strike is optional and reaches from the construct's
    // own space, so any living creature other than the caster can be named.
    const casterId = props.currentActor.actor_id
    return all.filter(actor => (
      actor.actor_id !== casterId
      && actor.is_dead !== true
      && Number(actor.hp ?? 0) > 0
    ))
  }
  if (isRemainsSpell.value) {
    return [
      ...remainsObjectTargets.value,
      ...all.filter(actor => remainsTargetKind(actor) === 'reassert'),
    ]
  }
  if (spell.target_scope === 'self') {
    return all.filter(actor => actor.actor_id === props.currentActor?.actor_id)
  }
  const allied = (actor: RulesetCombatActor) => (
    actor.side ? actor.side === 'party' : actor.kind === props.currentActor?.kind
  )
  if (spell.mode === 'revive') {
    return all.filter(actor => allied(actor) && actor.kind === 'player' && actor.is_dead === true)
  }
  if (spell.target_side === 'ally') return all.filter(allied)
  if (spell.target_side === 'enemy') return all.filter(actor => !allied(actor))
  return all
})

const spellNeedsTargets = computed(() => {
  const spell = effectiveSpell.value
  if (!spell) return false
  if (spell.area_aim === 'angle') return false
  if (spell.mode === 'area' && props.grid.originPoint && !spell.chosen_subject) return false
  if (spell.mode === 'construct') return legalTargets.value.length > 0
  if (spell.mode === 'preserve') return true
  if (isRemainsSpell.value) return legalTargets.value.length > 0
  if (spell.mode === 'teleport' || spell.target_scope === 'self') return false
  return legalTargets.value.length > 0
})

watch([effectiveSpell, () => props.spellAction?.actor_id], ([spell, actorId], [previous, previousActorId]) => {
  if (!spell) return
  if (!isWish.value && selectedSpellRef.value !== spell.spell_ref) selectedSpellRef.value = spell.spell_ref
  if (!isWish.value && !spell.available_slot_levels.includes(selectedSlot.value)) {
    selectedSlot.value = spell.available_slot_levels[0] ?? 0
  }
  declarationLabel.value = ''
  selectedResistType.value = spell.resist_choice?.[0] || ''
  const sameCast = actorId === previousActorId && spell.spell_ref === previous?.spell_ref
  if (!sameCast || !spell.damage_type_choice?.includes(selectedDamageType.value)) {
    selectedDamageType.value = spell.damage_type_choice?.[0] || ''
  }
  selectedSummonCreatureType.value = spell.summon_creature_types?.[0] || ''
  const firstLegal = legalTargets.value[0]?.actor_id || ''
  selectedTargetCount.value = 1
  selectedTargets.value = [spell.mode === 'construct' ? '' : firstLegal]
}, { immediate: true })

watch(() => effectiveSpell.value?.spell_ref, () => {
  selectedSummonForm.value = ''
  selectedSummonCreatureType.value = effectiveSpell.value?.summon_creature_types?.[0] || ''
})

watch(spellTargetLimit, limit => {
  if (selectedTargetCount.value > limit) {
    selectedTargetCount.value = limit
    selectedTargets.value = selectedTargets.value.slice(0, limit)
  }
})

const spellAimDegrees = computed<number | null>(() => {
  if (effectiveSpell.value?.area_aim !== 'angle') return null
  const aimId = selectedTargets.value.find(Boolean) || ''
  const aimed = props.tokens.find(tok => tok.id === aimId) || null
  const deg = aimDegrees(props.grid.aimFrom, props.grid.originPoint ?? tokenAnchor(aimed))
  if (deg !== null) return deg
  return props.grid.aimFrom === null ? 0 : null
})

const spellTargetsValid = computed(() => {
  const spell = effectiveSpell.value
  if (!spell) return false
  const ids = selectedTargets.value.filter(Boolean)
  if (ids.length > spellTargetLimit.value) return false
  if (spell.mode === 'preserve' && (ids.length !== 1 || !remainsObjectTargets.value.some(t => t.actor_id === ids[0]))) return false
  if (!spell.repeat_targets && new Set(ids).size !== ids.length) return false
  if (spellNeedsTargets.value && !ids.length && spell.mode !== 'construct') return false
  if (spell.area_aim === 'angle' && spell.chosen_subject) return false
  if (spell.area_aim === 'angle' && spellAimDegrees.value === null) return false
  if (spell.resist_choice?.length && !selectedResistType.value) return false
  if (spell.damage_type_choice?.length && !selectedDamageType.value) return false
  if (spell.remove_condition_choices?.length && !removeConditionSelectionValid(
    spell.remove_condition_choices, removeCondition.value, ids[0] || '', props.spellAction?.targets || [],
  )) return false
  if (spell.mode === 'teleport' && !tp.value.valid) return false
  if (spell.mode === 'summon' && !isRemainsSpell.value) {
    const form = spell.summon_forms?.find(item => item.id === selectedSummonForm.value)
    if (spell.summon_forms?.length && !form) return false
    const types = spell.summon_creature_types || []
    if (!form?.creature_type && types.length > 1 && !types.includes(selectedSummonCreatureType.value)) return false
  }
  if (isRemainsSpell.value && !remainsKind.value) return false
  return true
})

const castPayload = computed<JsonRecord | null>(() => {
  const spell = effectiveSpell.value
  if (!spell || !props.spellAction || !spellTargetsValid.value) return null
  const picked = selectedTargets.value.filter(Boolean)
  const casterId = String(props.spellAction.actor_id || '')
  return buildCastPayload({
    actorId: casterId,
    spell,
    slotLevel: effectiveSlotLevel.value,
    // Remains spells keep the caster as the spell's target and name the
    // corpses / servants in their own payload lists below.
    targets: isRemainsSpell.value ? [casterId].filter(Boolean) : picked,
    origin: props.grid.originPoint,
    degrees: spellAimDegrees.value,
    resistType: isWish.value ? (wishState.value.resistType || selectedResistType.value) : selectedResistType.value,
    damageType: isWish.value ? (wishState.value.damageType || selectedDamageType.value) : selectedDamageType.value,
    removeCondition: removeCondition.value,
    teleportDistance: tp.value.distance,
    grid: props.grid.isGrid,
    teleportCell: tp.value.usableCell,
    teleportPassengers: tp.value.usablePassengers,
    summonForm: selectedSummonForm.value,
    summonCreatureType: selectedSummonCreatureType.value,
    summonDistance: tp.value.distance,
    summonCell: tp.value.usableCell,
    constructDistance: tp.value.distance,
    constructCell: tp.value.usableCell,
    summonRemains: isRemainsSpell.value && remainsKind.value === 'animate' ? picked : [],
    summonReassert: isRemainsSpell.value && remainsKind.value === 'reassert' ? picked : [],
    spendLuck: isWish.value ? false : declareLuck.value,
    overchannel: isWish.value ? false : declareMaximize.value,
    originActorId: isWish.value ? '' : castOriginId.value,
  })
})

const adjudicationPayload = computed<JsonRecord | null>(() => {
  const spell = selectedSpell.value
  if (!spell?.adjudication || !props.spellAction) return null
  const label = declarationLabel.value.trim()
  if (spell.required_targets && !label) return null
  const payload: JsonRecord = {
    type: 'cast_spell',
    actor_id: String(props.spellAction.actor_id || ''),
    spell_ref: spell.spell_ref,
    slot_level: Number(selectedSlot.value),
  }
  if (spell.required_targets) {
    payload.declarations = [{
      kind: spell.target_kind || 'object',
      label,
    }]
  }
  return payload
})

const stagePayload = computed<JsonRecord | null>(() => {
  const spell = selectedSpell.value
  if (!spell || !props.spellAction) return null
  if (isWish.value) {
    return buildCombatWishPayload(spell, String(props.spellAction.actor_id || ''), wishState.value, castPayload.value)
  }
  return spell.adjudication ? adjudicationPayload.value : castPayload.value
})

const spellPreview = useSpellPreview({
  gameKey: computed(() => props.gameKey),
  payload: computed(() => {
    const spell = selectedSpell.value
    if (isWish.value || spell?.adjudication) return null
    const placeable = spell?.mode === 'teleport' || props.grid.originPoint || (props.grid.canPlace && selectedTargets.value.some(Boolean))
    return placeable ? castPayload.value : null
  }),
  version: computed(() => props.stateVersion),
  enabled: computed(() => !props.busy),
  send: (gameKey, intent) => rulesetGameplayApi.previewIntent(gameKey, intent),
  describeError: cause => formatCombatError(cause, t),
})

watch(() => spellPreview.affected, ids => emit('preview-affected', [...ids]), { deep: true, immediate: true })
onBeforeUnmount(() => emit('preview-affected', []))

const nameOf = (id: string) => props.tokens.find(tok => tok.id === id)?.name || id
const previewNames = computed(() => spellPreview.affected.map(nameOf))
const anchorName = computed(() => fallbackAnchorName(effectiveSpell.value, selectedTargets.value, props.grid.originPoint,
  props.grid.canPlace && selectedSpell.value?.area_aim !== 'angle', nameOf))

function togglePlacement(): void {
  if (props.grid.placingOrigin) props.grid.clearPlacement()
  else props.grid.beginPlacement()
}

function stageSpell(): void {
  if (stagePayload.value) emit('stage', stagePayload.value)
}
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-3">
    <div v-if="spells.length" class="space-y-2.5">
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
        <DfField for-id="combat-spell-ref" :label="t('combatSpellLabel')" class="sm:col-span-2 space-y-1">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              size="xs"
              class="rounded-lg"
              :model-value="selectedSpellRef"
              @update:model-value="selectedSpellRef = String($event)"
            >
              <option v-for="s in spells" :key="s.spell_ref" :value="s.spell_ref">
                {{ s.name }} (Lv.{{ s.level ?? 0 }})
              </option>
            </DfSelect>
          </template>
        </DfField>
        <DfField
          v-if="selectedSpell?.available_slot_levels.length && !isWish"
          for-id="combat-spell-slot"
          :label="t('combatSpellSlotLabel')"
          class="space-y-1"
        >
          <template #default="{ id }">
            <DfSelect
              :id="id"
              size="xs"
              class="rounded-lg font-mono"
              :model-value="selectedSlot"
              @update:model-value="selectedSlot = Number($event)"
            >
              <option v-for="lvl in selectedSpell.available_slot_levels" :key="lvl" :value="lvl">
                {{ lvl === 0 ? t('combatDecisionSlotFree') : `Lv.${lvl}` }}
              </option>
            </DfSelect>
          </template>
        </DfField>
      </div>

      <!-- Adjudication spell: show the printed spell and require a declaration -->
      <template v-if="selectedSpell?.adjudication">
        <FieldSpellText :spell="selectedSpell" />
        <DfField
          v-if="selectedSpell.required_targets && !isWish"
          for-id="combat-adjudication-declaration"
          :label="t('fieldAdjudicationDeclarations')"
          class="space-y-1"
        >
          <template #default="{ id }">
            <DfInput
              :id="id"
              v-model="declarationLabel"
              :placeholder="t('fieldAdjudicationDeclarationPlaceholder')"
              class="h-8 text-xs"
              data-testid="combat-adjudication-declaration"
            />
          </template>
        </DfField>
      </template>

      <WishBranchControls
        v-if="isWish && selectedSpell?.branches"
        v-model="wishState"
        :branches="selectedSpell.branches"
        :replicate-options="selectedSpell.replicate_options || []"
        :targets="spellAction?.targets || []"
        :actor-id="currentActor?.actor_id || ''"
        context="combat"
        :busy="busy"
      />

      <RemoveConditionSelect
        v-if="effectiveSpell?.remove_condition_choices?.length"
        v-model="removeCondition"
        :choices="effectiveSpell.remove_condition_choices"
        :target-id="selectedTargets.find(Boolean) || ''"
        :targets="spellAction?.targets || []"
      />

      <!-- Borrowed Cast Origin -->
      <CastOriginSelect
        v-if="!selectedSpell?.adjudication && !isWish && spellAction?.origins?.length"
        v-model="castOriginId"
        :origins="spellAction.origins"
      />

      <!-- AoE Placement & Multi-Target / Multi-Beam -->
      <SpellPlacementPanel
        v-if="!selectedSpell?.adjudication || isWishDuplicateBranch"
        v-model:targets="selectedTargets"
        v-model:target-count="selectedTargetCount"
        :can-place="grid.canPlace"
        :placing="grid.placingOrigin"
        :origin="grid.originPoint"
        :aim-mode="effectiveSpell?.area_aim === 'angle'"
        :aim-degrees="spellAimDegrees"
        :theater="Boolean(effectiveSpell?.mode === 'area' && !grid.isGrid)"
        :needs-chosen="Boolean(effectiveSpell?.chosen_subject)"
        :anchor-name="anchorName"
        :affected-names="previewNames"
        :preview-pending="spellPreview.loading"
        :preview-error="spellPreview.error"
        :target-limit="spellTargetLimit"
        :repeat-targets="Boolean(effectiveSpell?.repeat_targets)"
        :needs-targets="spellNeedsTargets"
        :legal-targets="legalTargets"
        @toggle="togglePlacement"
        @clear="grid.clearPlacement()"
      />

      <!-- Teleport destination / companions / failed-arrival warning (S0-MV S3-FE) -->
      <TeleportControls
        v-if="(!selectedSpell?.adjudication || isWishDuplicateBranch) && effectiveSpell?.mode === 'teleport'"
        :spell="effectiveSpell"
        :grid="grid.isGrid"
        :teleport="tp"
        :targets="spellAction?.targets || []"
        :preview-error="spellPreview.error"
        :preview-pending="spellPreview.loading"
      />

      <SummonControls
        v-if="(!selectedSpell?.adjudication || isWishDuplicateBranch) && (effectiveSpell?.mode === 'summon' || effectiveSpell?.mode === 'construct')"
        v-model:form="selectedSummonForm"
        v-model:creature-type="selectedSummonCreatureType"
        :spell="effectiveSpell"
        :grid="grid.isGrid"
        :placement="tp"
      />
      <!-- Extra spell parameters: resist type, luck, overchannel -->
      <div v-if="!selectedSpell?.adjudication && !isWish" class="flex flex-wrap items-center gap-3 text-xs text-[var(--text-secondary)]">
        <SpellChoiceSelect
          v-if="selectedSpell?.damage_type_choice?.length"
          v-model="selectedDamageType"
          :label="t('combatSpellDamageType')"
          :choices="selectedSpell.damage_type_choice"
          test-id="combat-spell-damage-type"
        />
        <SpellChoiceSelect
          v-if="selectedSpell?.resist_choice?.length"
          v-model="selectedResistType"
          :label="t('combatSpellResistType')"
          :choices="selectedSpell.resist_choice"
          test-id="combat-spell-resist"
        />
        <label v-if="spellAction?.lucky_available" class="inline-flex items-center gap-1.5 cursor-pointer">
          <DfSwitch v-model="declareLuck" :label="t('combatSpendLuck')" />
          <span>{{ t('combatSpendLuck') }}</span>
        </label>
        <label v-if="spellAction?.overchannel_available" class="inline-flex items-center gap-1.5 cursor-pointer">
          <DfSwitch v-model="declareMaximize" :label="t('combatSpellOverchannel')" />
          <span>{{ t('combatSpellOverchannel') }}</span>
        </label>
      </div>

      <DfButton size="xs" variant="primary" :disabled="!stagePayload || busy" :loading="busy" @click="stageSpell">
        <Wand2 class="h-3.5 w-3.5" />
        <span>{{ t('combatCastBtn') }}</span>
      </DfButton>
    </div>

    <!-- Unavailable Spells & Server Reasons -->
    <div v-if="unavailableSpells.length" class="pt-2 border-t border-[var(--border-subtle)] space-y-1" data-testid="spell-availability">
      <div class="text-[11px] font-semibold text-[var(--text-muted)]">{{ t('combatUnavailableSpells') }}</div>
      <div v-for="s in unavailableSpells" :key="s.spell_ref" class="text-[11px] flex flex-wrap justify-between gap-1 text-[var(--text-secondary)]">
        <strong>{{ s.name }}</strong>
        <span class="text-[var(--text-muted)]">{{ formatSpellBlockedReason(s.blocked_reason, t) }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
</style>
