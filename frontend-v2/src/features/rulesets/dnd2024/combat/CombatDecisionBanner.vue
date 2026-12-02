<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type {
  CharacterClassResource,
  JsonObject,
  RulesetCombatReactionFeature,
  RulesetCombatSpell,
  RulesetPendingDecision,
} from '@/api/types'
import type { combatCopy } from './combatCopy'

const props = defineProps<{
  decision: RulesetPendingDecision
  actors: Array<{ actor_id: string; class_resources?: CharacterClassResource[] }>
  busy: boolean
  zh: boolean
  copy: ReturnType<typeof combatCopy>
  spellText: {
    hit: string
    hitHint: string
    hitReaction: string
    hitReactionHint: (attacker: string, total: number, ac: number) => string
    castReaction: (name: string, bonus: number, blocks: boolean) => string
    useReactionFeature: (name: string, multiplier: number) => string
    declineReaction: string
    decline: string
    featFree: string
  }
  localizedTerm: (value: unknown) => string
  targetName: (actorId: string) => string
}>()

const emit = defineEmits<{
  decide: [option: string, extra?: JsonObject]
}>()

const reactionSpellRef = ref('')
const reactionSlot = ref(0)

const reactionSpells = computed(() => (props.decision.kind === 'hit_reaction_spell'
  ? (props.decision.spells as RulesetCombatSpell[] | undefined) || []
  : []))
const reactionFeatures = computed(() => (props.decision.kind === 'hit_reaction_spell'
  ? (props.decision.features as RulesetCombatReactionFeature[] | undefined) || []
  : []))
const reactionSpell = computed(() => (
  reactionSpells.value.find(item => item.spell_ref === reactionSpellRef.value) || reactionSpells.value[0] || null
))

watch(reactionSpell, spell => {
  if (!spell) return
  reactionSpellRef.value = spell.spell_ref
  if (!spell.available_slot_levels.includes(reactionSlot.value)) {
    reactionSlot.value = spell.available_slot_levels[0] ?? 0
  }
}, { immediate: true })

interface OutcomePreviewShape {
  attack_total?: number
  armor_class?: number
  critical?: boolean
  damage_amount?: number
  spells?: Array<{ spell_ref?: string; new_ac?: number; blocks_hit?: boolean }>
  features?: Array<{
    feature_id?: string
    effect_kind?: string
    damage_multiplier?: number
    reduced_damage?: number
    reduction_dice?: string
  }>
}

const outcomePreview = computed<OutcomePreviewShape | undefined>(
  () => (props.decision as unknown as { outcome_preview?: OutcomePreviewShape }).outcome_preview,
)

const reactionSpellBlocksHit = computed(() => {
  if (props.decision.kind !== 'hit_reaction_spell' || !reactionSpell.value) return false
  const attackTotal = Number(outcomePreview.value?.attack_total ?? props.decision.attack_total ?? 0)
  const baseAc = Number(outcomePreview.value?.armor_class ?? props.decision.armor_class ?? 0)
  const critical = Boolean(outcomePreview.value?.critical ?? (props.decision as JsonObject).critical)
  const spellRow = outcomePreview.value?.spells?.find(s => s.spell_ref === reactionSpell.value?.spell_ref)
  const newAc = Number(spellRow?.new_ac ?? (baseAc + Number(reactionSpell.value.armor_class_bonus || 0)))
  return spellRow?.blocks_hit ?? (!critical && attackTotal < newAc)
})

const outcomeSummary = computed<{ tone: 'blocks' | 'warn'; text: string } | null>(() => {
  if (props.decision.kind !== 'hit_reaction_spell') return null
  if (reactionSpell.value) {
    const attackTotal = Number(outcomePreview.value?.attack_total ?? props.decision.attack_total ?? 0)
    const baseAc = Number(outcomePreview.value?.armor_class ?? props.decision.armor_class ?? 0)
    const critical = Boolean(outcomePreview.value?.critical ?? (props.decision as JsonObject).critical)
    const spellRow = outcomePreview.value?.spells?.find(s => s.spell_ref === reactionSpell.value?.spell_ref)
    const newAc = Number(spellRow?.new_ac ?? (baseAc + Number(reactionSpell.value.armor_class_bonus || 0)))
    const blocks = reactionSpellBlocksHit.value
    if (props.zh) {
      return {
        tone: blocks ? 'blocks' : 'warn',
        text: blocks
          ? `✓ ${reactionSpell.value.name}：AC ${baseAc} → ${newAc}，可挡下本次 ${attackTotal} 命中`
          : critical
            ? `⚠ 重击必中：AC ${baseAc} → ${newAc} 无法挡下本次重击`
            : `⚠ ${reactionSpell.value.name}：AC ${baseAc} → ${newAc}，仍无法挡下本次 ${attackTotal} 命中`,
      }
    }
    return {
      tone: blocks ? 'blocks' : 'warn',
      text: blocks
        ? `✓ ${reactionSpell.value.name}: AC ${baseAc} → ${newAc} (blocks hit ${attackTotal})`
        : critical
          ? `⚠ Critical hit: AC ${baseAc} → ${newAc} cannot block a critical`
          : `⚠ ${reactionSpell.value.name}: AC ${baseAc} → ${newAc} (still hit by ${attackTotal})`,
    }
  }
  const primaryFeature = reactionFeatures.value[0]
  if (!primaryFeature) return null
  const previewFeature = outcomePreview.value?.features?.find(f => f.feature_id === primaryFeature.feature_id)
  const damageAmount = Number(outcomePreview.value?.damage_amount ?? 0)
  if (previewFeature && typeof previewFeature.reduced_damage === 'number') {
    return {
      tone: 'blocks',
      text: props.zh
        ? `✓ ${primaryFeature.name}：本次伤害 ${damageAmount} → ${previewFeature.reduced_damage}`
        : `✓ ${primaryFeature.name}: damage ${damageAmount} → ${previewFeature.reduced_damage}`,
    }
  }
  if (previewFeature?.reduction_dice) {
    return {
      tone: 'blocks',
      text: props.zh
        ? `✓ ${primaryFeature.name}：可掷 ${previewFeature.reduction_dice} 减免本次伤害`
        : `✓ ${primaryFeature.name}: roll ${previewFeature.reduction_dice} to reduce damage`,
    }
  }
  return null
})

const windowDecision = computed<JsonObject | null>(() => {
  const kind = String(props.decision.kind || '')
  return kind === 'check_window' || kind === 'damage_window'
    ? props.decision as unknown as JsonObject
    : null
})
const windowLabel = computed(() => (
  String(windowDecision.value?.kind || '') === 'damage_window'
    ? props.copy.damageWindow
    : props.copy.checkWindow
))
const windowCode = computed(() => String(windowDecision.value?.window_code || ''))
const windowAbility = computed(() => {
  const code = windowCode.value
  if (code === 'lucky_disadvantage') return props.copy.windowLucky
  if (code === 'cutting_words_check') return props.copy.windowCuttingCheck
  if (code === 'cutting_words_damage') return props.copy.windowCuttingDamage
  if (code === 'dark_ones_own_luck') return props.copy.windowDool
  return props.localizedTerm(code)
})
const windowHint = computed(() => {
  const code = windowCode.value
  if (code === 'lucky_disadvantage') return props.copy.windowHintLucky
  if (code === 'cutting_words_check') return props.copy.windowHintCuttingCheck
  if (code === 'cutting_words_damage') return props.copy.windowHintCuttingDamage
  if (code === 'dark_ones_own_luck') return props.copy.windowHintDool
  return ''
})
const windowOwner = computed(() => props.actors.find(
  actor => actor.actor_id === String(windowDecision.value?.window_owner_id || ''),
))
const windowResource = computed(() => {
  const rows = windowOwner.value?.class_resources
  return Array.isArray(rows)
    ? rows.find(row => row.id === String(windowDecision.value?.resource_id || '')) || null
    : null
})
const windowCheck = computed(() => {
  const check = windowDecision.value?.check
  return check && typeof check === 'object' ? check as JsonObject : null
})
const windowDamage = computed(() => {
  const damage = windowDecision.value?.damage_event
  return damage && typeof damage === 'object' ? damage as JsonObject : null
})
const windowRolls = computed(() => {
  const source = windowCheck.value?.rolls ?? windowDamage.value?.rolls
  return Array.isArray(source) ? source : []
})
const windowDie = computed(() => Number(
  windowDecision.value?.die_sides ?? windowDecision.value?.damage_sides ?? 0,
))
</script>

<template>
  <section class="decision-card" aria-live="assertive">
    <strong>{{ windowDecision ? `${windowLabel} · ${windowAbility}` : decision.kind === 'melee_hit_spell' ? spellText.hit : decision.kind === 'hit_reaction_spell' ? spellText.hitReaction : `${copy.reaction} · ${localizedTerm(decision.kind)}` }}</strong>
    <p v-if="decision.kind === 'melee_hit_spell'">{{ spellText.hitHint }}</p>
    <template v-if="windowDecision">
      <p>{{ windowHint }}</p>
      <dl class="window-facts">
        <div v-if="windowRolls.length">
          <dt>{{ copy.windowRolls }}</dt>
          <dd>{{ windowRolls.join(' / ') }}</dd>
        </div>
        <div v-if="windowCheck">
          <dt>{{ copy.windowTotal }}</dt>
          <dd>{{ windowCheck.natural }} → {{ windowCheck.total }} vs {{ windowCheck.target }}</dd>
        </div>
        <div v-if="windowDamage">
          <dt>{{ copy.windowDamage }}</dt>
          <dd>{{ windowDamage.amount }} · {{ localizedTerm(windowDamage.damage_type) }}</dd>
        </div>
        <div v-if="windowResource">
          <dt>{{ copy.windowResource }}</dt>
          <dd>{{ windowResource.name }} {{ windowResource.current }} / {{ windowResource.maximum }}</dd>
        </div>
        <div v-if="windowDie">
          <dt>{{ copy.windowDie }}</dt>
          <dd>d{{ windowDie }}</dd>
        </div>
      </dl>
      <div>
        <button v-if="decision.options.includes('spend')" class="combat-primary" :disabled="busy" @click="emit('decide', 'spend')">{{ copy.windowSpend }}</button>
        <button v-if="decision.options.includes('decline')" :disabled="busy" @click="emit('decide', 'decline')">{{ copy.windowDecline }}</button>
      </div>
    </template>
    <template v-else-if="decision.kind === 'hit_reaction_spell'">
      <p>{{ spellText.hitReactionHint(targetName(String(decision.attacker_id || '')), Number(decision.attack_total), Number(decision.armor_class)) }}</p>
      <p
        v-if="outcomeSummary"
        class="reaction-outcome-pill"
        :class="`is-${outcomeSummary.tone}`"
        data-testid="reaction-outcome-preview"
      >{{ outcomeSummary.text }}</p>
      <label v-if="reactionSpells.length > 1">{{ copy.spell }}
        <select v-model="reactionSpellRef">
          <option v-for="spell in reactionSpells" :key="spell.spell_ref" :value="spell.spell_ref">{{ spell.name }}</option>
        </select>
      </label>
      <label v-if="reactionSpell && reactionSpell.available_slot_levels.length > 1">{{ copy.slot }}
        <select v-model.number="reactionSlot">
          <option v-for="slot in reactionSpell.available_slot_levels" :key="slot" :value="slot">{{ slot === 0 ? spellText.featFree : `${slot}` }}</option>
        </select>
      </label>
      <div>
        <button v-if="reactionSpell" class="combat-primary" :disabled="busy" @click="emit('decide', 'cast', { spell_ref: reactionSpell.spell_ref, slot_level: reactionSlot })">
          {{ spellText.castReaction(reactionSpell.name, Number(reactionSpell.armor_class_bonus || 0), reactionSpellBlocksHit) }}
        </button>
        <button
          v-for="feature in reactionFeatures"
          :key="feature.feature_id"
          :disabled="busy"
          @click="emit('decide', 'feature', { feature_id: feature.feature_id })"
        >{{ spellText.useReactionFeature(feature.name, Number(feature.damage_multiplier)) }}</button>
        <button :disabled="busy" @click="emit('decide', 'decline')">{{ spellText.declineReaction }}</button>
      </div>
    </template>
    <div v-else>
      <button v-if="decision.options.includes('counter')" class="combat-primary" :disabled="busy" @click="emit('decide', 'counter')">{{ copy.counter }}</button>
      <button v-if="decision.options.includes('resolve')" class="combat-primary" :disabled="busy" @click="emit('decide', 'resolve')">{{ copy.resolve }}</button>
      <button :disabled="busy" @click="emit('decide', 'decline')">{{ decision.kind === 'melee_hit_spell' ? spellText.decline : copy.decline }}</button>
    </div>
  </section>
</template>

<style scoped>
.decision-card {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px;
  border: 1px solid #c2974a;
  border-radius: 12px;
  background: #322716;
}
.decision-card div { display: flex; gap: 7px; flex-wrap: wrap; }
.decision-card .window-facts { display: grid; gap: 4px; margin: 4px 0; }
.decision-card .window-facts div { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 8px; justify-content: start; }
.decision-card .window-facts dt { color: #d8c39a; font-size: 11px; }
.decision-card .window-facts dd { margin: 0; font-size: 12px; }
button, select { min-height: 44px; font: inherit; }
.combat-primary { display: inline-flex; align-items: center; justify-content: center; gap: 6px; border-color: #c59443; background: #a56f24; color: white; }
.reaction-outcome-pill {
  margin: 0;
  padding: 7px 10px;
  border-radius: 8px;
  font-size: 12px;
  font-weight: 700;
}
.reaction-outcome-pill.is-blocks {
  border: 1px solid #4e9b85;
  background: rgb(40 123 100 / 24%);
  color: #cff5e6;
}
.reaction-outcome-pill.is-warn {
  border: 1px solid #c99244;
  background: rgb(186 128 40 / 22%);
  color: #fce2b6;
}
@media (max-width: 700px) {
  .decision-card { align-items: stretch; flex-direction: column; }
}
</style>
