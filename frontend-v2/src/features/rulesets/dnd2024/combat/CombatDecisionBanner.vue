<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type {
  CharacterClassResource,
  JsonObject,
  RulesetCombatReactionFeature,
  RulesetCombatSpell,
  RulesetHitTriggerOption,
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
      text: props.copy.reactionReducedDamage(primaryFeature.name, damageAmount, previewFeature.reduced_damage),
    }
  }
  if (previewFeature?.reduction_dice) {
    return {
      tone: 'blocks',
      text: props.copy.reactionReductionDice(primaryFeature.name, previewFeature.reduction_dice),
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

interface TriggerPick {
  damage_type?: string
  slot_level?: number
  heal?: boolean
  condition?: boolean
}

const hitTriggers = computed<RulesetHitTriggerOption[]>(() => (
  props.decision.kind === 'hit_trigger' ? props.decision.triggers || [] : []
))
const triggerPicks = ref<Record<string, TriggerPick>>({})

watch(hitTriggers, rows => {
  const next: Record<string, TriggerPick> = {}
  for (const row of rows) {
    const id = String(row.trigger_id || '')
    const prev = triggerPicks.value[id] || {}
    const pick: TriggerPick = {}
    const types = row.damage_types || []
    if (types.length > 1) {
      pick.damage_type = prev.damage_type && types.includes(prev.damage_type)
        ? prev.damage_type
        : types[0]
    }
    const levels = row.available_slot_levels || []
    if (levels.length) {
      pick.slot_level = typeof prev.slot_level === 'number' && levels.includes(prev.slot_level)
        ? prev.slot_level
        : Number(row.default_slot_level ?? levels[0])
    }
    if (row.heal) pick.heal = Boolean(prev.heal) && Number(row.hit_dice_available || 0) > 0
    if (row.condition?.optional) pick.condition = Boolean(prev.condition)
    next[id] = pick
  }
  triggerPicks.value = next
}, { immediate: true })

function pickOf(row: RulesetHitTriggerOption): TriggerPick {
  return triggerPicks.value[String(row.trigger_id || '')] || {}
}

function onTriggerPick(
  row: RulesetHitTriggerOption, key: keyof TriggerPick, event: Event,
): void {
  const target = event.target as HTMLInputElement | HTMLSelectElement
  const raw = target instanceof HTMLInputElement ? target.checked : target.value
  const id = String(row.trigger_id || '')
  const pick = triggerPicks.value[id] || (triggerPicks.value[id] = {})
  if (key === 'slot_level') pick.slot_level = Number(raw)
  else if (key === 'heal' || key === 'condition') pick[key] = Boolean(raw)
  else pick.damage_type = String(raw)
}

function triggerLabel(row: RulesetHitTriggerOption): string {
  return row.source === 'spell'
    ? String(row.name || props.localizedTerm(row.spell_ref))
    : String(props.localizedTerm(row.feature_id))
}

function chooseTrigger(row: RulesetHitTriggerOption): void {
  const pick = pickOf(row)
  const trigger: JsonObject = { trigger_id: String(row.trigger_id || '') }
  if (pick.damage_type) trigger.damage_type = pick.damage_type
  if (typeof pick.slot_level === 'number') trigger.slot_level = pick.slot_level
  if (pick.heal) trigger.heal = true
  if (pick.condition) trigger.condition = true
  emit('decide', 'choice', { trigger })
}
</script>

<template>
  <section class="decision-card" aria-live="assertive">
    <strong>{{ windowDecision ? `${windowLabel} · ${windowAbility}` : decision.kind === 'hit_trigger' ? spellText.hit : decision.kind === 'hit_reaction_spell' ? spellText.hitReaction : `${copy.reaction} · ${localizedTerm(decision.kind)}` }}</strong>
    <p v-if="decision.kind === 'hit_trigger'">{{ spellText.hitHint }}</p>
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
    <template v-else-if="decision.kind === 'hit_trigger'">
      <div v-for="row in hitTriggers" :key="String(row.trigger_id)" class="hit-trigger-row" :data-trigger-id="String(row.trigger_id)">
        <span>{{ triggerLabel(row) }}<template v-if="row.damage_dice"> · {{ row.damage_dice }}</template></span>
        <select v-if="(row.damage_types || []).length > 1" :value="pickOf(row).damage_type" :aria-label="copy.hitTriggerType" @change="onTriggerPick(row, 'damage_type', $event)">
          <option v-for="type in row.damage_types" :key="type" :value="type">{{ localizedTerm(type) }}</option>
        </select>
        <select v-if="row.available_slot_levels?.length" :value="pickOf(row).slot_level" :aria-label="copy.hitTriggerSlot" @change="onTriggerPick(row, 'slot_level', $event)">
          <option v-for="level in row.available_slot_levels" :key="level" :value="level">{{ level === 0 ? copy.hitTriggerSlotFree : `${level}` }}</option>
        </select>
        <label v-if="row.condition?.optional"><input type="checkbox" :checked="Boolean(pickOf(row).condition)" @change="onTriggerPick(row, 'condition', $event)"> {{ copy.hitTriggerCondition }} {{ localizedTerm(row.condition.code) }}</label>
        <label v-if="row.heal"><input type="checkbox" :checked="Boolean(pickOf(row).heal)" :disabled="Number(row.hit_dice_available || 0) <= 0" @change="onTriggerPick(row, 'heal', $event)"> {{ copy.hitTriggerHeal }}</label>
        <button class="combat-primary" :disabled="busy" @click="chooseTrigger(row)">{{ copy.hitTriggerChoose }} {{ triggerLabel(row) }}</button>
      </div>
      <button :disabled="busy" @click="emit('decide', 'done')">{{ copy.hitTriggerDone }}</button>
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
      <button :disabled="busy" @click="emit('decide', 'decline')">{{ copy.decline }}</button>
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
