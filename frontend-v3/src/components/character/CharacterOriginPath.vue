<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Dices } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { useAppLocale } from '@/lib/i18n'
import { classSkillFill, rollDiceFormula } from '@/pages/characters/characterSchemaHelper'
import {
  adjacentCareersFor,
  birthrightHint,
  buildLureOptions,
  heirloomRoll,
  homeWorldPulls as homeWorldPullsText,
  originAdjacent,
  originSourceMatches,
  originTraitsFor,
  profitFactorRoll,
  generateDefaultShip,
  resolveOriginChart,
  rollInBand,
  startingWounds,
} from '@/pages/characters/characterOriginHelper'
import type { ChoiceRecord } from '@/pages/characters/characterOriginHelper'
import type { CharacterFormDraft, RuleAttrSpec } from './CharacterSheetForm.vue'
import CharacterOriginChoices from './CharacterOriginChoices.vue'

// Origin Path chart trace (RT creation): Home World → Birthright → Lure of the
// Void → Trials and Travails → Motivation, then the chart's Career row (the
// class picker in CharacterSheetForm, constrained via draft.origin.adjacent_careers).
//
// The book's method is a CONTINUOUS LINE: each tile connects to the tile
// directly below/above the previous pick or immediately adjacent in the same
// row. Rows carry six tiles in print order (the lure row's tiles are name+option
// pairs; the tile is the name, the option is a within-tile choice), so list
// index ±1 proxies the printed columns. Non-adjacent tiles are disabled;
// changing an earlier row cascade-clears the downstream picks. The GM-variants
// toggle lifts the constraint (the chart's own rule allows relaxed variants).
//
// Mutates the shared draft in place (same defineModel pattern as the form —
// attributes/skills/hp/origin ride the draft).
const props = defineProps<{
  ruleAttributes?: RuleAttrSpec[]
  skillBaseLookup?: Record<string, { base?: number; formula?: string }>
  originPath?: Record<string, unknown>
}>()

const draft = defineModel<CharacterFormDraft>({ required: true })
const { t } = useAppLocale()
const attrList = computed<RuleAttrSpec[]>(() => props.ruleAttributes ?? [])

type OriginRow = Record<string, unknown>

const originChart = computed<Record<string, unknown>>(() => resolveOriginChart(props.originPath))
const originHomeWorlds = computed(() => (originChart.value.home_worlds ?? []) as OriginRow[])
const originBirthrights = computed(() => (originChart.value.birthrights ?? []) as OriginRow[])
const originLureOptions = computed(() => buildLureOptions(originChart.value))
const originTrials = computed(() => (originChart.value.trials_and_travails ?? []) as OriginRow[])
const originMotivations = computed(() => (originChart.value.motivations ?? []) as OriginRow[])
const originAdjacencyHint = computed(() => String(originChart.value.adjacency_rule ?? ''))

const selHome = ref('')
const selBirth = ref('')
const selLure = ref('')
const selTrials = ref('')
const selMotiv = ref('')
const homeIdx = ref<number | null>(null)
const birthIdx = ref<number | null>(null)
const lureIdx = ref<number | null>(null)
const trialsIdx = ref<number | null>(null)
const motivIdx = ref<number | null>(null)
const gmVariants = ref(false)
const fateRoll = ref(0)
const pfRoll = ref(0)
const heirloomRollVal = ref(0)
const woundsBreakdown = ref<{ base: number; modifier: number; total: number } | null>(null)
const appliedMods = ref<Record<string, number>>({})
const choicePicks = ref<Record<string, string>>({})

const originPicked = computed(() =>
  [selHome.value, selBirth.value, selLure.value, selTrials.value, selMotiv.value].filter(Boolean))

const originBreadcrumb = computed(() => originPicked.value.join(' → '))

// The Origin Path DECIDES the character's origin/identity: the five tiles
// compose the narrative field (draft.race) the GM prompt reads. Editable — a
// GM may nuance it — but the trace is the source of truth and re-derives on
// every pick change.
const derivedIdentity = computed(() => originPicked.value.join(' · '))

const traceComplete = computed(() =>
  homeIdx.value !== null && birthIdx.value !== null && lureIdx.value !== null
  && trialsIdx.value !== null && motivIdx.value !== null)

// The Career row (chart row 6) constrained to tiles adjacent to the Motivation
// pick — published on draft.origin so the form's class picker can disable the rest.
// GM variants lift the constraint entirely: [] publishes "any career allowed".
const adjacentCareers = computed(() =>
  adjacentCareersFor(
    (originChart.value.career_row_order ?? []) as string[],
    originMotivations.value.length, motivIdx.value, gmVariants.value,
  ),
)

// Toggling GM variants changes the published career constraint — re-publish.
watch(gmVariants, () => publishOrigin())

// Choice picks recorded by CharacterOriginChoices (labels + mechanical deltas);
// recomputeAppliedMods applies the deltas, publishOrigin carries them.
const choiceRecords = ref<Record<string, ChoiceRecord>>({})

function onChoiceRecords(records: Record<string, ChoiceRecord>) {
  choiceRecords.value = records
  recomputeAppliedMods()
  publishOrigin()
}

/** Handle a grant applied from CharacterOriginChoices (skill-descriptor, points, etc.). */
function onGrantApplied(apply: { id: string; type: string; label: string; result: any }) {
  const { type, result } = apply
  if (type === 'skill-descriptor') {
    const { name, governing, training } = result
    const govKey = governing.toLowerCase()
    const value = training === 'trained'
      ? (Number(draft.value.attributes?.[govKey]) || 0)
      : 0
    // Avoid duplicate skills
    const exists = draft.value.skills.some(s => String(s.name).toLowerCase() === String(name).toLowerCase())
    if (!exists) {
      draft.value.skills = [...draft.value.skills, { name, value }]
    }
    publishOrigin()
  } else if (type === 'points') {
    const { resource, rolled } = result
    // Store the resource grant result on the character sheet for later application
    const sheet = draft.value.character_sheet ?? {}
    const grants = (sheet.grants ?? []) as Array<Record<string, unknown>>
    grants.push({ type, resource, amount: rolled, label: apply.label })
    draft.value.character_sheet = { ...sheet, grants }
    publishOrigin()
  }
}

function tileDisabled(prevIdx: number | null, optIdx: number): boolean {
  return !gmVariants.value && !originAdjacent(prevIdx, optIdx)
}

/** Changing row R invalidates every downstream pick (the line must stay continuous). */
function cascadeClear(fromRow: number) {
  if (fromRow < 1) { birthIdx.value = null; selBirth.value = '' }
  if (fromRow < 2) { lureIdx.value = null; selLure.value = '' }
  if (fromRow < 3) { trialsIdx.value = null; selTrials.value = '' }
  if (fromRow < 4) { motivIdx.value = null; selMotiv.value = '' }
}

const homeWorldPulls = computed(() =>
  homeWorldPullsText(originHomeWorlds.value.find(h => h.name === selHome.value)))

const originTraits = computed(() =>
  originTraitsFor(originHomeWorlds.value, selHome.value, originTrials.value, selTrials.value))

const fateBonuses = computed(() =>
  ((originChart.value.fate_point_modifiers ?? []) as OriginRow[])
    .filter(m => originSourceMatches(String(m.source ?? ''), originPicked.value))
    .map(m => ({ source: String(m.source ?? ''), delta: Number(m.delta ?? 0) })))

const fateTotal = computed(() => {
  const hw = originHomeWorlds.value.find(h => h.name === selHome.value)
  const base = rollInBand(hw?.fate_points as Record<string, number> | undefined, fateRoll.value || 1) ?? 0
  return base + fateBonuses.value.reduce((a, b) => a + b.delta, 0)
})

const endurance = computed(() => selMotiv.value === 'Endurance')

const pfResult = computed(() =>
  profitFactorRoll(
    originChart.value.profit_factor_table_1_5 as Array<Record<string, unknown>> | undefined,
    originChart.value.profit_factor_modifiers as Array<Record<string, unknown>> | undefined,
    originPicked.value, pfRoll.value || 1))

const pfDisplay = computed(() => {
  const r = pfResult.value
  if (!r) return '—'
  const total = r.profit_factor + r.delta
  const ship = r.ship_points != null ? ` · ${r.ship_points} ship-points` : ''
  return `PF ${total}${ship}${r.reading ? ` — ${r.reading}` : ''}`
})

const heirloomItem = computed(() =>
  heirloomRollVal.value
    ? (heirloomRoll(originChart.value.heirloom_items_table_1_2 as Array<Record<string, unknown>> | undefined, heirloomRollVal.value) ?? '')
    : '')

function toughnessKey(): string {
  const hit = attrList.value.find(a => /^t$|tough/i.test(String(a.key)) || /toughness/i.test(String(a.name ?? '')))
  return hit?.key ?? 't'
}

function recomputeWounds() {
  const hw = originHomeWorlds.value.find(h => h.name === selHome.value)
  const tv = Number(draft.value.attributes[toughnessKey()]) || 0
  const mod = hw?.wounds_modifier != null ? String(hw.wounds_modifier) : undefined
  woundsBreakdown.value = startingWounds(tv, mod, endurance.value)
  draft.value.hp = woundsBreakdown.value.total
  draft.value.max_hp = woundsBreakdown.value.total
}

function publishOrigin() {
  if (!originPicked.value.length) {
    draft.value.origin = undefined
    return
  }
  draft.value.race = derivedIdentity.value
  const chosen: Record<string, { label: string; pick: string }> = {}
  for (const [id, rec] of Object.entries(choiceRecords.value)) {
    chosen[id] = { label: rec.label, pick: rec.pick }
  }
  draft.value.origin = {
    home_world: selHome.value || null,
    birthright: selBirth.value || null,
    lure_of_the_void: selLure.value || null,
    trials_and_travails: selTrials.value || null,
    motivation: selMotiv.value || null,
    derived_identity: derivedIdentity.value,
    choices: chosen,
    fate_roll: fateRoll.value || null,
    fate: fateTotal.value,
    wounds: woundsBreakdown.value,
    profit_factor: pfResult.value,
    heirloom: heirloomItem.value || null,
    adjacent_careers: adjacentCareers.value,
    trace_complete: traceComplete.value,
  }

  // Auto-generate the inherited ship from the profit factor table result so
  // the character starts with a ship instead of requiring manual entry.
  if (pfResult.value) {
    draft.value.character_sheet = {
      ...(draft.value.character_sheet ?? {}),
      ship: generateDefaultShip(pfResult.value),
      // Profit Factor is the Rogue Trader's abstract wealth/influence score,
      // carried from the origin roll into the character sheet for display.
      profit_factor: pfResult.value.profit_factor,
    }
  }
}

function addStartingSkills() {
  const hw = originHomeWorlds.value.find(h => h.name === selHome.value)
  if (!hw) return
  const existing = new Set(draft.value.skills.map(s => String(s.name)))
  const additions = ((hw.starting_skills ?? []) as unknown[])
    .map(String)
    .filter(s => s && !existing.has(s))
    .map(s => classSkillFill([s], props.skillBaseLookup ?? {}, draft.value.attributes as Record<string, number>)[0]!)
  if (additions.length) draft.value.skills = [...draft.value.skills, ...additions]
}

/** Re-apply every mechanical modifier from scratch: home-world characteristic
 *  modifiers + picked choices (+3 Agility, characteristic-of-choice bonuses).
 *  One revert map (appliedMods) keeps re-picking idempotent. */
function recomputeAppliedMods() {
  const next = { ...draft.value.attributes }
  const clampTo = (key: string, value: number) => {
    const attr = attrList.value.find(a => a.key === key)
    const lo = Number(attr?.min ?? 1)
    const hi = Number(attr?.max ?? 99)
    return Math.max(lo, Math.min(hi, value))
  }
  for (const [k, m] of Object.entries(appliedMods.value)) {
    next[k] = clampTo(k, (Number(next[k]) || 0) - m)
  }
  appliedMods.value = {}
  const hw = originHomeWorlds.value.find(h => h.name === selHome.value)
  if (hw) {
    for (const [k, m] of Object.entries((hw.characteristic_modifiers ?? {}) as Record<string, number>)) {
      if (!(k in next)) continue
      next[k] = clampTo(k, (Number(next[k]) || 0) + Number(m))
      appliedMods.value[k] = (appliedMods.value[k] ?? 0) + Number(m)
    }
  }
  for (const rec of Object.values(choiceRecords.value)) {
    if (rec.key && rec.delta != null && rec.key in next) {
      next[rec.key] = clampTo(rec.key, (Number(next[rec.key]) || 0) + rec.delta)
      appliedMods.value[rec.key] = (appliedMods.value[rec.key] ?? 0) + rec.delta
    }
  }
  draft.value.attributes = next
}

function onHomeWorldChange(value: unknown) {
  selHome.value = String(value ?? '')
  homeIdx.value = selHome.value
    ? originHomeWorlds.value.findIndex(h => h.name === selHome.value)
    : null
  if (homeIdx.value === -1) homeIdx.value = null
  cascadeClear(0)
  recomputeAppliedMods()
  addStartingSkills()
  if (selHome.value) {
    fateRoll.value = rollDiceFormula('1d10') ?? 1
    recomputeWounds()
  } else {
    woundsBreakdown.value = null
  }
  publishOrigin()
}

function onOriginPick(which: 'birth' | 'lure' | 'trials' | 'motivation', value: unknown) {
  const v = String(value ?? '')
  if (which === 'birth') {
    selBirth.value = v
    birthIdx.value = v ? originBirthrights.value.findIndex(b => b.name === v) : null
    if (birthIdx.value === -1) birthIdx.value = null
    cascadeClear(1)
  } else if (which === 'lure') {
    selLure.value = v
    const opt = originLureOptions.value.find(x => x.label === v)
    lureIdx.value = opt ? (opt.nameIdx as number) : null
    cascadeClear(2)
  } else if (which === 'trials') {
    selTrials.value = v
    trialsIdx.value = v ? originTrials.value.findIndex(x => x.name === v) : null
    if (trialsIdx.value === -1) trialsIdx.value = null
    cascadeClear(3)
  } else {
    selMotiv.value = v
    motivIdx.value = v ? originMotivations.value.findIndex(m => m.name === v) : null
    if (motivIdx.value === -1) motivIdx.value = null
  }
  recomputeAppliedMods()
  if (selHome.value) recomputeWounds()
  publishOrigin()
}

function rerollFate() {
  fateRoll.value = rollDiceFormula('1d10') ?? 1
  publishOrigin()
}

function rerollWounds() {
  if (selHome.value) {
    recomputeWounds()
    publishOrigin()
  }
}

function rollPf() {
  pfRoll.value = rollDiceFormula('1d10') ?? 1
  publishOrigin()
}

function rollHeirloom() {
  heirloomRollVal.value = rollDiceFormula('1d100') ?? 1
  publishOrigin()
}
</script>

<template>
  <section v-if="originHomeWorlds.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3.5 space-y-2.5">
    <div class="flex items-start justify-between gap-2">
      <strong class="font-semibold text-[var(--text-primary)]">{{ t('originPath') }}</strong>
      <span class="text-[10px] leading-4 text-[var(--text-muted)] text-right max-w-[60%]">{{ originAdjacencyHint }}</span>
    </div>
    <p class="text-[10px] text-[var(--text-muted)]">{{ t('originCareHint') }}</p>
    <div v-if="originPicked.length" class="flex flex-wrap items-center gap-x-2 gap-y-1 text-[10px]">
      <span class="text-[var(--text-secondary)]">{{ originBreadcrumb }}</span>
      <span
        v-if="traceComplete"
        class="rounded-full border border-[var(--border-subtle)] px-1.5 py-0.5 text-[var(--text-muted)]"
      >{{ t('originTraceComplete') }}</span>
    </div>
    <div class="flex items-center gap-1.5 text-[10px] text-[var(--text-muted)]">
      <DfSwitch v-model="gmVariants" :label="t('originGmVariants')" />
      <span>{{ t('originGmVariants') }}</span>
    </div>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-2">
      <div class="space-y-1">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('originHomeWorld') }}</label>
        <DfSelect :model-value="selHome" size="xs" @update:model-value="onHomeWorldChange">
          <option value="">—</option>
          <option v-for="hw in originHomeWorlds" :key="String(hw.name)" :value="String(hw.name)">{{ hw.name }}</option>
        </DfSelect>
        <p v-if="homeWorldPulls" class="text-[10px] text-[var(--text-muted)]">{{ t('originPullsToward') }}: {{ homeWorldPulls }}</p>
      </div>
      <div class="space-y-1">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('originBirthright') }}</label>
        <DfSelect :model-value="selBirth" size="xs" @update:model-value="onOriginPick('birth', $event)">
          <option value="">—</option>
          <option
            v-for="(b, bi) in originBirthrights"
            :key="String(b.name)"
            :value="String(b.name)"
            :title="birthrightHint(b)"
            :disabled="tileDisabled(homeIdx, bi)"
          >{{ b.name }}</option>
        </DfSelect>
      </div>
      <div class="space-y-1">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('originLure') }}</label>
        <DfSelect :model-value="selLure" size="xs" @update:model-value="onOriginPick('lure', $event)">
          <option value="">—</option>
          <option
            v-for="l in originLureOptions"
            :key="String(l.label as string)"
            :value="l.label"
            :title="String(l.effect as string)"
            :disabled="tileDisabled(birthIdx, (l.nameIdx as number))"
          >{{ l.label }}</option>
        </DfSelect>
      </div>
      <div class="space-y-1">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('originTrials') }}</label>
        <DfSelect :model-value="selTrials" size="xs" @update:model-value="onOriginPick('trials', $event)">
          <option value="">—</option>
          <option
            v-for="(tr, ti) in originTrials"
            :key="String(tr.name)"
            :value="String(tr.name)"
            :disabled="tileDisabled(lureIdx, ti)"
          >{{ tr.name }}</option>
        </DfSelect>
      </div>
      <div class="space-y-1">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('originMotivation') }}</label>
        <DfSelect :model-value="selMotiv" size="xs" @update:model-value="onOriginPick('motivation', $event)">
          <option value="">—</option>
          <option
            v-for="(m, mi) in originMotivations"
            :key="String(m.name)"
            :value="String(m.name)"
            :title="String(m.effect ?? '')"
            :disabled="tileDisabled(trialsIdx, mi)"
          >{{ m.name }}</option>
        </DfSelect>
      </div>
    </div>
    <div v-if="selHome" class="space-y-1.5 rounded-lg border border-[var(--border-subtle)] p-2.5 text-xs">
      <div v-if="originTraits.length" class="space-y-0.5">
        <span class="font-semibold text-[var(--text-secondary)]">{{ t('originTraits') }}</span>
        <ul class="list-disc pl-4 space-y-0.5 text-[var(--text-secondary)]">
          <li v-for="(tr, i) in originTraits" :key="i">{{ tr }}</li>
        </ul>
      </div>
      <CharacterOriginChoices
        :home-worlds="originHomeWorlds"
        :birthrights="originBirthrights"
        :lure-options="originLureOptions"
        :trials="originTrials"
        :motivations="originMotivations"
        :sel-home="selHome"
        :sel-birth="selBirth"
        :sel-lure="selLure"
        :sel-trials="selTrials"
        :sel-motiv="selMotiv"
        :attr-list="attrList"
        v-model="choicePicks"
        @records="onChoiceRecords"
        @grant-applied="onGrantApplied"
      />
      <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span class="font-semibold">{{ t('originFate') }}: {{ fateTotal }}</span>
        <DfButton size="xs" variant="ghost" class="h-6 w-6 min-w-0 p-0" :aria-label="t('rollDice')" :title="t('rollDice')" @click="rerollFate">
          <Dices class="h-3 w-3" />
        </DfButton>
        <span v-if="fateBonuses.length" class="text-[10px] text-[var(--text-muted)]">
          {{ fateBonuses.map(b => `${b.source} ${b.delta >= 0 ? '+' : ''}${b.delta}`).join(', ') }}
        </span>
      </div>
      <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span class="font-semibold">{{ t('originWounds') }}: {{ woundsBreakdown?.total ?? 0 }}</span>
        <span v-if="woundsBreakdown" class="text-[10px] text-[var(--text-muted)]">
          2×TB {{ woundsBreakdown.base }} + {{ woundsBreakdown.modifier }}{{ endurance ? ' +1 Endurance' : '' }}
        </span>
        <DfButton size="xs" variant="ghost" class="h-6 w-6 min-w-0 p-0" :aria-label="t('rollDice')" :title="t('rollDice')" @click="rerollWounds">
          <Dices class="h-3 w-3" />
        </DfButton>
      </div>
      <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span class="font-semibold">{{ t('originProfitFactor') }}: {{ pfDisplay }}</span>
        <DfButton size="xs" variant="ghost" class="h-6 w-6 min-w-0 p-0" :aria-label="t('rollDice')" :title="t('rollDice')" @click="rollPf">
          <Dices class="h-3 w-3" />
        </DfButton>
      </div>
      <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span class="font-semibold">{{ t('originHeirloom') }}: {{ heirloomItem || '—' }}</span>
        <DfButton size="xs" variant="ghost" class="h-6 w-6 min-w-0 p-0" :aria-label="t('rollDice')" :title="t('rollDice')" @click="rollHeirloom">
          <Dices class="h-3 w-3" />
        </DfButton>
      </div>
    </div>
  </section>
</template>
