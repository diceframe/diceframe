<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertTriangle, Check, ShieldAlert, Sparkles, Zap } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import HeroicInspirationDecision from './HeroicInspirationDecision.vue'
import TriggerWindowDecision from './TriggerWindowDecision.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { localizeCombatTerm } from './combatSupport'
import type {
  RulesetCombatActor,
  RulesetCombatReactionFeature,
  RulesetCombatSpell,
  RulesetHitTriggerOption,
  RulesetPendingDecision,
} from '@/features/rulesets/contracts/playContract'
const props = withDefaults(defineProps<{
  decision: RulesetPendingDecision
  actors?: RulesetCombatActor[]
  busy?: boolean
  sticky?: boolean
}>(), {
  actors: () => [],
  busy: false,
  sticky: false,
})
const emit = defineEmits<{
  decide: [option: string, extra?: JsonRecord]
}>()
const { t } = useAppLocale()
const localizedTerm = (val: unknown) => localizeCombatTerm(val, t)
const targetName = (actorId: string) => (
  props.actors.find(a => a.actor_id === actorId)?.name || actorId || t('combatNone')
)
// --- hit_reaction_spell state ---
const reactionSpellRef = ref('')
const reactionSlot = ref(0)
const reactionSpells = computed<RulesetCombatSpell[]>(() => (
  props.decision.kind === 'hit_reaction_spell' ? props.decision.spells || [] : []
))
const reactionFeatures = computed<RulesetCombatReactionFeature[]>(() => (
  props.decision.kind === 'hit_reaction_spell' ? props.decision.features || [] : []
))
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

const outcomePreview = computed(() => props.decision.outcome_preview)

const reactionSpellBlocksHit = computed(() => {
  if (props.decision.kind !== 'hit_reaction_spell' || !reactionSpell.value) return false
  const attackTotal = Number(outcomePreview.value?.attack_total ?? props.decision.attack_total ?? 0)
  const baseAc = Number(outcomePreview.value?.armor_class ?? props.decision.armor_class ?? 0)
  const critical = Boolean(outcomePreview.value?.critical ?? props.decision.critical)
  const spellRow = outcomePreview.value?.spells?.find(s => s.spell_ref === reactionSpell.value?.spell_ref)
  const newAc = Number(spellRow?.new_ac ?? (baseAc + Number(reactionSpell.value.armor_class_bonus || 0)))
  return spellRow?.blocks_hit ?? (!critical && attackTotal < newAc)
})

const outcomeSummary = computed<{ tone: 'blocks' | 'warn'; text: string } | null>(() => {
  if (props.decision.kind !== 'hit_reaction_spell') return null
  if (reactionSpell.value) {
    const attackTotal = Number(outcomePreview.value?.attack_total ?? props.decision.attack_total ?? 0)
    const baseAc = Number(outcomePreview.value?.armor_class ?? props.decision.armor_class ?? 0)
    const critical = Boolean(outcomePreview.value?.critical ?? props.decision.critical)
    const spellRow = outcomePreview.value?.spells?.find(s => s.spell_ref === reactionSpell.value?.spell_ref)
    const newAc = Number(spellRow?.new_ac ?? (baseAc + Number(reactionSpell.value.armor_class_bonus || 0)))
    const blocks = reactionSpellBlocksHit.value
    if (blocks) {
      return {
        tone: 'blocks',
        text: t('combatDecisionReactionBlocks', {
          name: reactionSpell.value.name,
          baseAc,
          newAc,
          total: attackTotal,
        }),
      }
    }
    return {
      tone: 'warn',
      text: critical
        ? t('combatDecisionReactionCritical', { baseAc, newAc })
        : t('combatDecisionReactionStillHit', {
          name: reactionSpell.value.name,
          baseAc,
          newAc,
          total: attackTotal,
        }),
    }
  }
  const primaryFeature = reactionFeatures.value[0]
  if (!primaryFeature) return null
  const previewFeature = outcomePreview.value?.features?.find(f => f.feature_id === primaryFeature.feature_id)
  const damageAmount = Number(outcomePreview.value?.damage_amount ?? 0)
  if (previewFeature && typeof previewFeature.reduced_damage === 'number') {
    return {
      tone: 'blocks',
      text: t('combatDecisionReactionReduced', {
        name: primaryFeature.name,
        before: damageAmount,
        after: previewFeature.reduced_damage,
      }),
    }
  }
  if (previewFeature?.reduction_dice) {
    return {
      tone: 'blocks',
      text: t('combatDecisionReactionDice', {
        name: primaryFeature.name,
        dice: previewFeature.reduction_dice,
      }),
    }
  }
  return null
})

// --- check_window / damage_window state ---
const isWindow = computed(() => props.decision.kind === 'check_window' || props.decision.kind === 'damage_window')
const windowCode = computed(() => String(props.decision.window_code || ''))
const windowOwner = computed(() => props.actors.find(a => a.actor_id === String(props.decision.window_owner_id || '')))
const windowResource = computed(() => (
  windowOwner.value?.class_resources?.find(r => r.id === String(props.decision.resource_id || '')) || null
))
const windowCheck = computed(() => (
  props.decision.check && typeof props.decision.check === 'object' ? props.decision.check : null
))
const windowDamage = computed(() => (
  props.decision.damage_event && typeof props.decision.damage_event === 'object' ? props.decision.damage_event : null
))
const windowRolls = computed(() => {
  const source = windowCheck.value?.rolls ?? windowDamage.value?.rolls
  return Array.isArray(source) ? source : []
})
const windowDie = computed(() => Number(props.decision.die_sides ?? props.decision.damage_sides ?? 0))

// --- hit_trigger state ---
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
      pick.damage_type = prev.damage_type && types.includes(prev.damage_type) ? prev.damage_type : types[0]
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

function updatePick(row: RulesetHitTriggerOption, key: keyof TriggerPick, value: string | number | boolean): void {
  const id = String(row.trigger_id || '')
  const pick = triggerPicks.value[id] || (triggerPicks.value[id] = {})
  if (key === 'slot_level') pick.slot_level = Number(value)
  else if (key === 'heal' || key === 'condition') pick[key] = Boolean(value)
  else pick.damage_type = String(value)
}

function triggerLabel(row: RulesetHitTriggerOption): string {
  return row.source === 'spell'
    ? String(row.name || localizedTerm(row.spell_ref))
    : String(row.name || localizedTerm(row.feature_id))
}

function chooseTrigger(row: RulesetHitTriggerOption): void {
  const pick = pickOf(row)
  const trigger: JsonRecord = { trigger_id: String(row.trigger_id || '') }
  if (pick.damage_type) trigger.damage_type = pick.damage_type
  if (typeof pick.slot_level === 'number') trigger.slot_level = pick.slot_level
  if (pick.heal) trigger.heal = true
  if (pick.condition) trigger.condition = true
  emit('decide', 'choice', { trigger })
}

const decisionOptions = computed(() => (Array.isArray(props.decision.options) ? props.decision.options : []))
const optionStrings = computed(() => decisionOptions.value.map(o => (
  typeof o === 'string' ? o : String((o as JsonRecord).id || (o as JsonRecord).value || '')
)))

const rerollWindowCode = computed(() => (
  props.decision.kind === 'check_window' ? String(props.decision.window_code || '') : ''
))
const isHeroicDecision = computed(() => (
  props.decision.kind === 'heroic_inspiration_transfer'
  || rerollWindowCode.value === 'heroic_inspiration'
  || rerollWindowCode.value === 'halfling_luck'
))
const heading = computed(() => {
  if (rerollWindowCode.value === 'heroic_inspiration') return t('combatDecisionHeroicRerollTitle')
  if (rerollWindowCode.value === 'halfling_luck') return t('combatDecisionLuckRerollTitle')
  if (props.decision.kind === 'heroic_inspiration_transfer') return t('combatDecisionHeroicTransferTitle')
  if (isWindow.value) {
    const kindLabel = props.decision.kind === 'damage_window'
      ? t('combatDecisionDamageWindow')
      : t('combatDecisionCheckWindow')
    return `${kindLabel} · ${localizedTerm(windowCode.value)}`
  }
  if (props.decision.kind === 'hit_trigger') return t('combatDecisionHitTriggerTitle')
  if (props.decision.kind === 'hit_reaction_spell') return t('combatDecisionHitReactionTitle')
  if (props.decision.kind === 'trigger_window') return t('combatDecisionTriggerTitle')
  if (props.decision.kind === 'legendary_resistance') return t('combatDecisionLegendaryResistanceTitle')
  return String(props.decision.title || props.decision.prompt || `${t('rulesetTermReaction')} · ${localizedTerm(props.decision.kind)}`)
})</script>

<template>
  <section
    class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3.5 space-y-2.5 shadow-sm"
    :class="{ 'sticky top-2 z-20 backdrop-blur-md': sticky }"
    aria-live="assertive"
    data-testid="combat-decision-banner"
  >
    <div class="flex items-center gap-2 text-xs font-bold text-[var(--accent-strong)]">
      <Zap v-if="decision.kind === 'hit_trigger'" class="h-4 w-4 shrink-0" />
      <ShieldAlert v-else-if="decision.kind === 'hit_reaction_spell'" class="h-4 w-4 shrink-0" />
      <AlertTriangle v-else-if="decision.kind === 'trigger_window'" class="h-4 w-4 shrink-0" />
      <Sparkles v-else class="h-4 w-4 shrink-0" />
      <span>{{ heading }}</span>
    </div>

    <!-- Heroic Inspiration: reroll / transfer -->
    <HeroicInspirationDecision
      v-if="isHeroicDecision"
      :decision="decision"
      :actors="actors"
      :busy="busy"
      @decide="(option, extra) => emit('decide', option, extra)"
    />

    <!-- Check / Damage Window -->
    <template v-else-if="isWindow">
      <dl class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
        <div v-if="windowRolls.length" class="rounded-lg bg-[var(--bg-surface-1)]/80 px-2.5 py-1.5">
          <dt class="text-[10px] text-[var(--text-muted)]">{{ t('combatDecisionRolls') }}</dt>
          <dd class="font-mono font-semibold text-[var(--text-primary)]">{{ windowRolls.join(' / ') }}</dd>
        </div>
        <div v-if="windowCheck" class="rounded-lg bg-[var(--bg-surface-1)]/80 px-2.5 py-1.5">
          <dt class="text-[10px] text-[var(--text-muted)]">{{ t('combatDecisionTotal') }}</dt>
          <dd class="font-mono font-semibold text-[var(--text-primary)]">
            {{ windowCheck.natural }} → {{ windowCheck.total }} vs {{ windowCheck.target }}
          </dd>
        </div>
        <div v-if="windowDamage" class="rounded-lg bg-[var(--bg-surface-1)]/80 px-2.5 py-1.5">
          <dt class="text-[10px] text-[var(--text-muted)]">{{ t('combatDecisionDamage') }}</dt>
          <dd class="font-mono font-semibold text-[var(--text-primary)]">
            {{ windowDamage.amount }} · {{ localizedTerm(windowDamage.damage_type) }}
          </dd>
        </div>
        <div v-if="windowResource" class="rounded-lg bg-[var(--bg-surface-1)]/80 px-2.5 py-1.5">
          <dt class="text-[10px] text-[var(--text-muted)]">{{ t('combatDecisionResource') }}</dt>
          <dd class="font-mono font-semibold text-[var(--text-primary)]">
            {{ windowResource.name }} {{ windowResource.current }}/{{ windowResource.maximum }}
          </dd>
        </div>
        <div v-if="windowDie" class="rounded-lg bg-[var(--bg-surface-1)]/80 px-2.5 py-1.5">
          <dt class="text-[10px] text-[var(--text-muted)]">{{ t('combatDecisionDie') }}</dt>
          <dd class="font-mono font-semibold text-[var(--text-primary)]">d{{ windowDie }}</dd>
        </div>
      </dl>
      <div class="flex flex-wrap gap-2">
        <DfButton v-if="optionStrings.includes('spend')" size="xs" variant="primary" :loading="busy" @click="emit('decide', 'spend')">
          {{ t('combatDecisionSpend') }}
        </DfButton>
        <DfButton v-if="optionStrings.includes('decline')" size="xs" variant="outline" :loading="busy" @click="emit('decide', 'decline')">
          {{ t('combatDecisionDecline') }}
        </DfButton>
      </div>
    </template>

    <!-- Hit Trigger (Smite / Lifedrinker / etc.) -->
    <template v-else-if="decision.kind === 'hit_trigger'">
      <p class="text-xs text-[var(--text-secondary)]">{{ t('combatDecisionHitTriggerHint') }}</p>
      <div class="space-y-2">
        <div
          v-for="row in hitTriggers"
          :key="String(row.trigger_id)"
          class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 flex flex-wrap items-center gap-2 text-xs"
          :data-trigger-id="String(row.trigger_id)"
        >
          <strong class="text-[var(--text-primary)]">
            {{ triggerLabel(row) }}<template v-if="row.damage_dice"> · {{ row.damage_dice }}</template>
          </strong>
          <DfSelect
            v-if="(row.damage_types || []).length > 1"
            size="xs"
            class="rounded-md"
            :aria-label="t('combatEditorDamageType')"
            :model-value="pickOf(row).damage_type || ''"
            @update:model-value="updatePick(row, 'damage_type', String($event))"
          >
            <option v-for="dtype in row.damage_types" :key="dtype" :value="dtype">
              {{ localizedTerm(dtype) }}
            </option>
          </DfSelect>
          <DfSelect
            v-if="row.available_slot_levels?.length"
            size="xs"
            class="rounded-md font-mono"
            :aria-label="t('combatSpellSlotLabel')"
            :model-value="pickOf(row).slot_level ?? 0"
            @update:model-value="updatePick(row, 'slot_level', Number($event))"
          >
            <option v-for="lvl in row.available_slot_levels" :key="lvl" :value="lvl">
              {{ lvl === 0 ? t('combatDecisionSlotFree') : `Lv.${lvl}` }}
            </option>
          </DfSelect>
          <label v-if="row.condition?.optional" class="inline-flex items-center gap-1 cursor-pointer">
            <DfSwitch
              :model-value="Boolean(pickOf(row).condition)"
              :label="`${t('combatDecisionApplyCond')} ${localizedTerm(row.condition.code)}`"
              @update:model-value="updatePick(row, 'condition', $event)"
            />
            <span>{{ t('combatDecisionApplyCond') }} {{ localizedTerm(row.condition.code) }}</span>
          </label>
          <label v-if="row.heal" class="inline-flex items-center gap-1 cursor-pointer">
            <DfSwitch
              :model-value="Boolean(pickOf(row).heal)"
              :disabled="Number(row.hit_dice_available || 0) <= 0"
              :label="t('combatDecisionSpendHitDieHeal')"
              @update:model-value="updatePick(row, 'heal', $event)"
            />
            <span>{{ t('combatDecisionSpendHitDieHeal') }}</span>
          </label>
          <DfButton size="xs" variant="primary" :loading="busy" @click="chooseTrigger(row)">
            {{ t('combatDecisionUseTrigger', { name: triggerLabel(row) }) }}
          </DfButton>
        </div>
      </div>
      <DfButton size="xs" variant="outline" :loading="busy" @click="emit('decide', 'done')">
        {{ t('combatDecisionHitTriggerDone') }}
      </DfButton>
    </template>

    <!-- Hit Reaction Spell / Feature (Shield, Uncanny Dodge, etc.) -->
    <template v-else-if="decision.kind === 'hit_reaction_spell'">
      <p class="text-xs text-[var(--text-secondary)]">
        {{ t('combatDecisionHitReactionHint', {
          attacker: targetName(String(decision.attacker_id || '')),
          total: Number(decision.attack_total || 0),
          ac: Number(decision.armor_class || 0),
        }) }}
      </p>
      <div
        v-if="outcomeSummary"
        class="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold"
        :class="outcomeSummary.tone === 'blocks'
          ? 'bg-[var(--success-soft)] text-[var(--success)] border border-[var(--success)]/30'
          : 'bg-[var(--danger-soft)] text-[var(--danger)] border border-[var(--danger)]/30'"
        data-testid="reaction-outcome-preview"
      >
        <Check v-if="outcomeSummary.tone === 'blocks'" class="h-3.5 w-3.5 shrink-0" />
        <AlertTriangle v-else class="h-3.5 w-3.5 shrink-0" />
        <span>{{ outcomeSummary.text }}</span>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <DfSelect
          v-if="reactionSpells.length > 1"
          v-model="reactionSpellRef"
          size="xs"
          class="rounded-lg"
          :aria-label="t('combatSpellLabel')"
        >
          <option v-for="spell in reactionSpells" :key="spell.spell_ref" :value="spell.spell_ref">
            {{ spell.name }}
          </option>
        </DfSelect>
        <DfSelect
          v-if="reactionSpell && reactionSpell.available_slot_levels.length > 1"
          size="xs"
          class="rounded-lg font-mono"
          :aria-label="t('combatSpellSlotLabel')"
          :model-value="reactionSlot"
          @update:model-value="reactionSlot = Number($event)"
        >
          <option v-for="slot in reactionSpell.available_slot_levels" :key="slot" :value="slot">
            {{ slot === 0 ? t('combatDecisionSlotFree') : `Lv.${slot}` }}
          </option>
        </DfSelect>
        <DfButton
          v-if="reactionSpell"
          size="xs"
          variant="primary"
          :loading="busy"
          @click="emit('decide', 'cast', { spell_ref: reactionSpell.spell_ref, slot_level: reactionSlot })"
        >
          {{ t('combatDecisionCastReaction', {
            name: reactionSpell.name,
            bonus: Number(reactionSpell.armor_class_bonus || 0),
          }) }}
        </DfButton>
        <DfButton
          v-for="feat in reactionFeatures"
          :key="feat.feature_id"
          size="xs"
          variant="primary"
          :loading="busy"
          @click="emit('decide', 'feature', { feature_id: feat.feature_id })"
        >
          {{ feat.name }}
        </DfButton>
        <DfButton size="xs" variant="outline" :loading="busy" @click="emit('decide', 'decline')">
          {{ t('combatDecisionDecline') }}
        </DfButton>
      </div>
    </template>

    <!-- Generic Trigger Window (after_damage reaction offers) -->
    <TriggerWindowDecision
      v-else-if="decision.kind === 'trigger_window'"
      :decision="decision" :actors="actors" :busy="busy"
      @decide="(option, extra) => emit('decide', option, extra)"
    />

    <!-- Legendary Resistance (GAP-31) -->
    <template v-else-if="decision.kind === 'legendary_resistance'">
      <p class="text-xs text-[var(--text-secondary)]">
        {{ t('combatDecisionLegendaryResistanceHint', {
          actor: targetName(String(decision.actor_id || '')),
          total: Number((decision.check || {}).total ?? 0),
          dc: Number((decision.check || {}).target ?? 0),
          remaining: Number(decision.remaining ?? 0),
          perDay: Number(decision.per_day ?? 0),
        }) }}
      </p>
      <div class="flex flex-wrap items-center gap-2">
        <DfButton data-testid="legendary-resistance-use" size="xs" variant="primary" :loading="busy" @click="emit('decide', 'use')">
          {{ t('combatDecisionLegendaryResistanceUse') }}
        </DfButton>
        <DfButton data-testid="legendary-resistance-decline" size="xs" variant="outline" :loading="busy" @click="emit('decide', 'decline')">
          {{ t('combatDecisionDecline') }}
        </DfButton>
      </div>
    </template>

    <!-- Generic Pending Decision -->
    <template v-else>
      <p v-if="decision.description" class="text-xs text-[var(--text-secondary)]">
        {{ decision.description }}
      </p>
      <div class="flex flex-wrap gap-2">
        <template v-if="decisionOptions.length">
          <DfButton
            v-for="(opt, idx) in decisionOptions"
            :key="idx"
            size="xs"
            :variant="idx === 0 ? 'primary' : 'outline'"
            :loading="busy"
            @click="emit('decide', typeof opt === 'string' ? opt : String((opt as JsonRecord).id || (opt as JsonRecord).value || ''))"
          >
            {{ typeof opt === 'string' ? localizedTerm(opt) : String((opt as JsonRecord).label || (opt as JsonRecord).name || opt) }}
          </DfButton>
        </template>
        <template v-else>
          <DfButton size="xs" variant="primary" :loading="busy" @click="emit('decide', 'resolve')">
            {{ t('combatDecisionResolve') }}
          </DfButton>
          <DfButton size="xs" variant="outline" :loading="busy" @click="emit('decide', 'decline')">
            {{ t('combatDecisionDecline') }}
          </DfButton>
        </template>
      </div>
    </template>
  </section>
</template>
