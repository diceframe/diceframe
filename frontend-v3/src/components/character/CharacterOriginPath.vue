<script setup lang="ts">
import { computed, ref } from 'vue'
import { Dices } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import {
  classSkillFill,
  heirloomRoll,
  originSourceMatches,
  profitFactorRoll,
  rollDiceFormula,
  rollInBand,
  startingWounds,
} from '@/pages/characters/characterSchemaHelper'
import type { CharacterFormDraft, RuleAttrSpec } from './CharacterSheetForm.vue'

// Origin Path chart trace (RT creation): Home World → Birthright → Lure of the
// Void → Trials and Travails → Motivation. The chart's Career row is the class
// picker in CharacterSheetForm. Mutates the shared draft in place (same
// defineModel pattern as the form — attributes/skills/hp/origin ride the draft).
const props = defineProps<{
  ruleAttributes?: RuleAttrSpec[]
  skillBaseLookup?: Record<string, { base?: number; formula?: string }>
  originPath?: Record<string, unknown>
}>()

const draft = defineModel<CharacterFormDraft>({ required: true })
const { t } = useAppLocale()
const attrList = computed<RuleAttrSpec[]>(() => props.ruleAttributes ?? [])

type OriginRow = Record<string, unknown>

const originChart = computed<Record<string, unknown>>(() => {
  const op = (props.originPath ?? {}) as Record<string, unknown>
  return Array.isArray(op.home_worlds) && op.home_worlds.length ? op : {}
})
const originHomeWorlds = computed(() => (originChart.value.home_worlds ?? []) as OriginRow[])
const originBirthrights = computed(() => (originChart.value.birthrights ?? []) as OriginRow[])
const originLureOptions = computed(() => {
  const out: Array<{ label: string; effect: string }> = []
  for (const entry of (originChart.value.lure_of_the_void ?? []) as OriginRow[]) {
    for (const opt of (entry.options ?? []) as OriginRow[]) {
      out.push({
        label: `${String(entry.name ?? '')}: ${String(opt.option ?? '')}`,
        effect: String(opt.effect ?? ''),
      })
    }
  }
  return out
})
const originTrials = computed(() => (originChart.value.trials_and_travails ?? []) as OriginRow[])
const originMotivations = computed(() => (originChart.value.movitations ?? []) as OriginRow[])
const originAdjacencyHint = computed(() => String(originChart.value.adjacency_rule ?? ''))

const selHome = ref('')
const selBirth = ref('')
const selLure = ref('')
const selTrials = ref('')
const selMotiv = ref('')
const fateRoll = ref(0)
const pfRoll = ref(0)
const heirloomRollVal = ref(0)
const woundsBreakdown = ref<{ base: number; modifier: number; total: number } | null>(null)
const appliedHomeMods = ref<Record<string, number> | null>(null)

const originPicked = computed(() =>
  [selHome.value, selBirth.value, selLure.value, selTrials.value, selMotiv.value].filter(Boolean))

function birthrightHint(b: OriginRow): string {
  const grants = String(b.grants ?? '')
  const suffers = String(b.suffers ?? '')
  return [grants, suffers ? `Suffers: ${suffers}` : ''].filter(Boolean).join(' · ')
}

const homeWorldPulls = computed(() => {
  const hw = originHomeWorlds.value.find(h => h.name === selHome.value)
  const pulls = hw?.pulls_toward
  return Array.isArray(pulls) ? pulls.map(String).join(', ') : ''
})

const originTraits = computed(() => {
  const out: string[] = []
  const hw = originHomeWorlds.value.find(h => h.name === selHome.value)
  for (const t of ((hw?.traits ?? []) as unknown[])) out.push(String(t))
  const tr = originTrials.value.find(x => x.name === selTrials.value)
  for (const t of ((tr?.traits ?? []) as unknown[])) out.push(String(t))
  return out
})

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
  draft.value.origin = {
    home_world: selHome.value || null,
    birthright: selBirth.value || null,
    lure_of_the_void: selLure.value || null,
    trials_and_travails: selTrials.value || null,
    motivation: selMotiv.value || null,
    fate_roll: fateRoll.value || null,
    fate: fateTotal.value,
    wounds: woundsBreakdown.value,
    profit_factor: pfResult.value,
    heirloom: heirloomItem.value || null,
  }
}

function applyHomeWorldMods() {
  // revert the previous home world's modifiers before applying new ones
  if (appliedHomeMods.value) {
    const next = { ...draft.value.attributes }
    for (const [k, m] of Object.entries(appliedHomeMods.value)) {
      const attr = attrList.value.find(a => a.key === k)
      const lo = Number(attr?.min ?? 1)
      const hi = Number(attr?.max ?? 99)
      next[k] = Math.max(lo, Math.min(hi, (Number(next[k]) || 0) - m))
    }
    draft.value.attributes = next
    appliedHomeMods.value = null
  }
  const hw = originHomeWorlds.value.find(h => h.name === selHome.value)
  if (!hw) return
  const mods = (hw.characteristic_modifiers ?? {}) as Record<string, number>
  const next = { ...draft.value.attributes }
  const applied: Record<string, number> = {}
  for (const [k, m] of Object.entries(mods)) {
    if (!(k in next)) continue
    const attr = attrList.value.find(a => a.key === k)
    const lo = Number(attr?.min ?? 1)
    const hi = Number(attr?.max ?? 99)
    next[k] = Math.max(lo, Math.min(hi, (Number(next[k]) || 0) + Number(m)))
    applied[k] = Number(m)
  }
  draft.value.attributes = next
  appliedHomeMods.value = applied
  // starting skills ride along (base values via the same lookup the class fill uses)
  const existing = new Set(draft.value.skills.map(s => String(s.name)))
  const additions = ((hw.starting_skills ?? []) as unknown[])
    .map(String)
    .filter(s => s && !existing.has(s))
    .map(s => classSkillFill([s], props.skillBaseLookup ?? {}, draft.value.attributes as Record<string, number>)[0]!)
  if (additions.length) draft.value.skills = [...draft.value.skills, ...additions]
}

function onHomeWorldChange(value: unknown) {
  selHome.value = String(value ?? '')
  applyHomeWorldMods()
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
  if (which === 'birth') selBirth.value = v
  else if (which === 'lure') selLure.value = v
  else if (which === 'trials') selTrials.value = v
  else selMotiv.value = v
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
          <option v-for="b in originBirthrights" :key="String(b.name)" :value="String(b.name)" :title="birthrightHint(b)">{{ b.name }}</option>
        </DfSelect>
      </div>
      <div class="space-y-1">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('originLure') }}</label>
        <DfSelect :model-value="selLure" size="xs" @update:model-value="onOriginPick('lure', $event)">
          <option value="">—</option>
          <option v-for="l in originLureOptions" :key="l.label" :value="l.label" :title="l.effect">{{ l.label }}</option>
        </DfSelect>
      </div>
      <div class="space-y-1">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('originTrials') }}</label>
        <DfSelect :model-value="selTrials" size="xs" @update:model-value="onOriginPick('trials', $event)">
          <option value="">—</option>
          <option v-for="tr in originTrials" :key="String(tr.name)" :value="String(tr.name)">{{ tr.name }}</option>
        </DfSelect>
      </div>
      <div class="space-y-1">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('originMotivation') }}</label>
        <DfSelect :model-value="selMotiv" size="xs" @update:model-value="onOriginPick('motivation', $event)">
          <option value="">—</option>
          <option v-for="m in originMotivations" :key="String(m.name)" :value="String(m.name)" :title="String(m.effect ?? '')">{{ m.name }}</option>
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
