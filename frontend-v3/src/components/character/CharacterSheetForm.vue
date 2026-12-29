<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronDown, ChevronUp, Dices, Info, Plus, Sparkles, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import PortraitPickerModal from '@/pages/characters/PortraitPickerModal.vue'
import type { CharacterPortrait } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { localizeAttrKey } from '@/lib/ruleDisplay'
import { stableRowKey } from '@/lib/stableKey'
import { bookSkillFill, classSkillFill, parseStartingSkillsBook, rerollAttributeValue, rollDiceFormula } from '@/pages/characters/characterSchemaHelper'
import CharacterOriginPath from './CharacterOriginPath.vue'
import CharacterGrants from './CharacterGrants.vue'

export interface RuleAttrSpec {
  key: string
  name?: string
  name_en?: string
  min?: number
  max?: number
  roll?: string
}

export interface CharacterSkillDraft {
  name: string
  value: string | number
  effect?: string
}

export interface CharacterFormDraft {
  character_name: string
  race: string
  /** Character sheet data (ship, equipment, etc.) carried from creation into play. */
  character_sheet?: Record<string, unknown>
  class: string
  level: number
  hp: string | number
  max_hp: string | number
  background: string
  portrait: CharacterPortrait | null
  attributes: Record<string, number>
  skills: CharacterSkillDraft[]
  /** Class-granted starter gear (set programmatically on class selection). */
  equipment?: Array<Record<string, unknown>>
  inventory?: Array<Record<string, unknown>>
  /** Origin Path trace summary (picks + fate/wounds/PF/heirloom results). */
  origin?: Record<string, unknown>
}

const draft = defineModel<CharacterFormDraft>({ required: true })

const props = defineProps<{
  mode: 'join' | 'play-free' | 'play-authoritative'
  ruleId?: string
  seed?: string
  ruleAttributes?: RuleAttrSpec[]
  attributeBudget?: number
  /** Class options from the rule schema (rule_classes) — renders a picker when present. */
  ruleClasses?: string[]
  /** Per-class skill pools from the rule meta (skill_pools). */
  skillPools?: Record<string, string[]>
  /** Skill base lookup from the rule meta ({base, formula} per skill). */
  skillBaseLookup?: Record<string, { base?: number; formula?: string }>
  /** Origin Path chart from the rule template (origin_path) — the creation trace. */
  originPath?: Record<string, unknown>
  /** Per-class starter gear from the schema (class_starter_items). */
  classStarterItems?: Record<string, { equipment?: Array<Record<string, unknown>>; inventory?: Array<Record<string, unknown>> }>
  /** Per-class book-faithful Rank-1 skill packages (rule_meta.starting_skills_book). */
  startingSkillsBook?: Record<string, string>
}>()

const { locale, t } = useAppLocale()
const portraitModalOpen = ref(false)
const openSkillEffects = ref<Record<string, boolean>>({})

const isAuthoritativePlay = computed(() => props.mode === 'play-authoritative')
const showLevelAndMaxHp = computed(() => props.mode === 'play-free')
const attrList = computed<RuleAttrSpec[]>(() => props.ruleAttributes || [])
const attrSum = computed(() =>
  attrList.value.reduce((acc, a) => acc + (Number(draft.value.attributes[a.key]) || 0), 0),
)
const attrOverLimit = computed(() => Boolean(props.attributeBudget && attrSum.value > props.attributeBudget))

function fillSuggestedAttributes() {
  const list = attrList.value
  if (!list.length) return
  const budget = props.attributeBudget || 0
  const avg = budget > 0 ? Math.floor(budget / list.length) : 0
  const next: Record<string, number> = { ...draft.value.attributes }
  for (const attr of list) {
    const min = Number(attr.min ?? 1)
    const max = Number(attr.max ?? 20)
    const formula = rollDiceFormula(attr.roll)
    if (formula !== null) {
      // Roll-formula attributes roll within [min, max] instead of splitting the budget.
      next[attr.key] = Math.min(max, Math.max(min, formula))
      continue
    }
    const mid = avg > 0 ? Math.min(max, Math.max(min, avg)) : Math.round((min + max) / 2)
    next[attr.key] = mid
  }
  draft.value.attributes = next
}

const classOptions = computed(() => props.ruleClasses ?? [])

// When the origin trace reaches the Motivation row, the chart's Career row is
// constrained to tiles adjacent to that pick (the origin component publishes
// them on draft.origin.adjacent_careers).
const adjacentCareers = computed(() => {
  const o = draft.value.origin as Record<string, unknown> | undefined
  const ac = o?.adjacent_careers
  return Array.isArray(ac) ? ac.map(String) : []
})

// The trace is the source of truth: a selected class the Motivation tile no
// longer reaches is cleared (GM variants publish [] → no constraint, nothing clears).
watch(adjacentCareers, (next) => {
  if (next.length > 0 && draft.value.class && !next.includes(draft.value.class)) {
    draft.value.class = ''
  }
})

function rerollAttribute(key: string) {
  const attr = attrList.value.find(a => a.key === key)
  if (!attr) return
  // Book method: re-roll ONE attribute and keep the new result even if worse.
  draft.value.attributes = { ...draft.value.attributes, [key]: rerollAttributeValue(attr) }
}

function onClassChange(value: unknown) {
  draft.value.class = String(value ?? '')
  fillClassSkills()
  grantClassGear()
}

function fillClassSkills() {
  // The book's package governs when present (descriptors + governing
  // characteristics ride along); the canonical-id pool is the fallback.
  const book = props.startingSkillsBook?.[draft.value.class]
  if (book) {
    draft.value.skills = bookSkillFill(
      book,
      attrList.value.map(a => String(a.key)),
      draft.value.attributes as Record<string, number>,
      props.skillBaseLookup ?? {},
    )
    return
  }
  const pool = props.skillPools?.[draft.value.class]
  if (!pool || !pool.length) return
  draft.value.skills = classSkillFill(
    pool,
    props.skillBaseLookup ?? {},
    draft.value.attributes as Record<string, number>,
  )
}

// The book package is the authoritative starting-skills source, but the fill
// above only ran on a USER class-change. A seat restored from the library
// (hydrateDraftFromSeat reassigns the model) carries its class + whatever
// skills it saved — so a stale or partial package stuck. Re-apply when the
// draft is replaced (hydrate) or the schema's skill data arrives late, but
// ONLY when the package is incomplete: a curated sheet (manual adds, home-world
// skills riding alongside) keeps its extras, and a book-complete sheet is a
// no-op. Keyed on the draft object identity + the schema props, so nested
// edits (skill values, attributes) never trigger it.
watch(
  () => [draft.value, props.startingSkillsBook, props.skillPools] as const,
  () => {
    const cls = draft.value.class
    if (!cls) return
    const book = props.startingSkillsBook?.[cls]
    if (book) {
      const want = parseStartingSkillsBook(book, attrList.value.map(a => String(a.key)))
      const have = new Set(draft.value.skills.map(s => String(s.name)))
      if (want.length && want.some(p => !have.has(p.name))) fillClassSkills()
      return
    }
    const pool = props.skillPools?.[cls]
    if (pool?.length && !draft.value.skills.length) fillClassSkills()
  },
  { immediate: true },
)

function grantClassGear() {
  const gear = props.classStarterItems?.[draft.value.class]
  if (!gear) return
  if (Array.isArray(gear.equipment) && gear.equipment.length) draft.value.equipment = gear.equipment
  if (Array.isArray(gear.inventory) && gear.inventory.length) draft.value.inventory = gear.inventory
}

function addSkill() {
  draft.value.skills.push({ name: '', value: '' })
}

function looseNumber(raw: string | number): number {
  const parsed = parseFloat(String(raw))
  return (Number.isNaN(parsed) ? raw : parsed) as number
}

function setAttribute(key: string, raw: string | number) {
  draft.value.attributes[key] = looseNumber(raw)
}

function setSkillValue(skill: CharacterSkillDraft, raw: string | number) {
  skill.value = raw
}

function removeSkill(idx: number) {
  const row = draft.value.skills[idx]
  if (row) delete openSkillEffects.value[stableRowKey(row, 'skill')]
  draft.value.skills.splice(idx, 1)
}
</script>

<template>
  <div class="space-y-4">
    <!-- Authoritative Boundary Notice (Play Mode Only) -->
    <div
      v-if="isAuthoritativePlay"
      class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/40 px-3.5 py-2.5 flex items-start gap-2 text-xs text-[var(--text-secondary)]"
    >
      <Info class="h-4 w-4 text-[var(--accent-strong)] shrink-0 mt-0.5" />
      <span>{{ t('authoritativeProfileOnlyHint') }}</span>
    </div>

    <!-- Portrait + Core Identity -->
    <div class="flex flex-col sm:flex-row items-start gap-4">
      <button
        type="button"
        class="group relative shrink-0 rounded-full cursor-pointer focus:outline-none"
        :title="t('changeAvatar')"
        @click="portraitModalOpen = true"
      >
        <PortraitImage
          :portrait="draft.portrait"
          :rule-id="ruleId"
          :seed="seed || draft.character_name || 'hero'"
          :name="draft.character_name"
          :size="68"
          class="ring-2 ring-[var(--accent-border)] group-hover:ring-[var(--accent-strong)] transition-all"
        />
        <span class="absolute -bottom-1 left-1/2 -translate-x-1/2 px-2 py-0.5 rounded-full bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[10px] font-medium text-[var(--accent-strong)] whitespace-nowrap shadow">
          {{ t('changeAvatar') }}
        </span>
      </button>

      <div class="flex-1 w-full grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div class="space-y-1" :class="isAuthoritativePlay ? 'sm:col-span-2' : ''">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('characterName') }}</label>
          <DfInput v-model="draft.character_name" :placeholder="t('characterNamePlaceholder')" />
        </div>

        <template v-if="!isAuthoritativePlay">
          <div v-if="showLevelAndMaxHp" class="space-y-1">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('levelLabel') }}</label>
            <DfInput v-model.number="draft.level" type="number" />
          </div>
          <div v-else class="space-y-1">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">HP</label>
            <DfInput v-model="draft.hp" type="number" :placeholder="t('leaveBlankAuto')" />
          </div>
          <div class="space-y-1">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('originIdentity') }}</label>
            <DfInput v-model="draft.race" />
          </div>
          <div class="space-y-1">
            <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('classRole') }}</label>
            <DfSelect
              v-if="classOptions.length"
              :model-value="draft.class"
              size="xs"
              @update:model-value="onClassChange"
            >
              <option value="">{{ t('chooseClass') }}</option>
              <option
                v-for="cls in classOptions"
                :key="cls"
                :value="cls"
                :disabled="adjacentCareers.length > 0 && !adjacentCareers.includes(cls)"
              >{{ cls }}</option>
            </DfSelect>
            <DfInput v-else v-model="draft.class" />
          </div>
          <template v-if="showLevelAndMaxHp">
            <div class="space-y-1">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">HP</label>
              <DfInput v-model.number="draft.hp" type="number" />
            </div>
            <div class="space-y-1">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('maxHpLabel') }}</label>
              <DfInput v-model.number="draft.max_hp" type="number" />
            </div>
          </template>
        </template>
      </div>
    </div>

    <template v-if="!isAuthoritativePlay">
      <!-- Dynamic Rule Attributes -->
      <section v-if="attrList.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3.5 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
          <strong class="font-semibold text-[var(--text-primary)]">{{ t('attributes') }}</strong>
          <div class="flex items-center gap-2">
            <span class="font-mono text-[11px]" :class="attrOverLimit ? 'text-[var(--warning)] font-semibold' : 'text-[var(--text-muted)]'">
              {{ t('attrSum') }} {{ attrSum }}<template v-if="attributeBudget"> / {{ attributeBudget }}</template>
            </span>
            <DfButton size="xs" variant="outline" @click="fillSuggestedAttributes">
              <Sparkles class="h-3 w-3" /><span>{{ t('fillSuggestedValues') }}</span>
            </DfButton>
          </div>
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-2.5">
          <div v-for="attr in attrList" :key="attr.key" class="grid grid-cols-[4.5rem_minmax(0,1fr)_3.75rem_1.75rem] items-center gap-2 text-xs min-w-0">
            <span
              class="font-medium text-[var(--text-secondary)] truncate"
              :title="localizeAttrKey(attr.key, t, [attr as unknown as Record<string, unknown>], locale)"
            >
              {{ localizeAttrKey(attr.key, t, [attr as unknown as Record<string, unknown>], locale) }}
            </span>
            <input
              v-model.number="draft.attributes[attr.key]"
              type="range"
              :min="attr.min ?? 1"
              :max="attr.max ?? 20"
              class="min-w-0 w-full accent-[var(--accent)]"
            />
            <DfInput
              type="number"
              class="h-7 min-w-0 rounded-lg px-1.5 text-center font-mono text-xs"
              :aria-label="localizeAttrKey(attr.key, t, [attr as unknown as Record<string, unknown>], locale)"
              :model-value="draft.attributes[attr.key]"
              @update:model-value="setAttribute(attr.key, $event)"
            />
            <DfButton
              size="xs"
              variant="ghost"
              class="h-7 w-7 min-w-0 p-0"
              :aria-label="t('rerollAttribute')"
              :title="t('rerollAttribute')"
              @click="rerollAttribute(attr.key)"
            >
              <Dices class="h-3 w-3" />
            </DfButton>
          </div>
        </div>
      </section>
      <CharacterOriginPath v-model="draft" :rule-attributes="attrList" :skill-base-lookup="skillBaseLookup" :origin-path="originPath" />
      <CharacterGrants v-model="draft" :origin-path="originPath" :rule-attributes="attrList" :skill-base-lookup="skillBaseLookup" />

      <!-- Skills List -->
      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3.5 space-y-2.5">
        <div class="flex items-center justify-between gap-2">
          <strong class="text-xs font-semibold text-[var(--text-primary)]">{{ t('skills') }}</strong>
          <DfButton size="xs" variant="outline" @click="addSkill">
            <Plus class="h-3 w-3" /><span>{{ t('addSkill') }}</span>
          </DfButton>
        </div>
        <div v-if="draft.skills.length" class="space-y-2">
          <div v-for="(sk, idx) in draft.skills" :key="stableRowKey(sk, 'skill')" class="space-y-1.5">
            <div class="flex items-center gap-1.5">
              <DfInput v-model="sk.name" :placeholder="t('skillName')" class="flex-1" />
              <DfInput
                type="number"
                class="h-9 w-20 px-2 font-mono text-xs"
                :aria-label="t('numericValue')"
                :placeholder="t('numericValue')"
                :model-value="sk.value"
                @update:model-value="setSkillValue(sk, $event)"
              />
              <button
                type="button"
                class="h-9 px-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] text-[var(--text-secondary)] hover:text-[var(--accent-strong)] inline-flex items-center gap-0.5 cursor-pointer"
                :title="t('skillEffect')"
                @click="openSkillEffects[stableRowKey(sk, 'skill')] = !openSkillEffects[stableRowKey(sk, 'skill')]"
              >
                <ChevronUp v-if="openSkillEffects[stableRowKey(sk, 'skill')]" class="h-3.5 w-3.5" />
                <ChevronDown v-else class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                class="h-9 w-8 rounded-xl grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer"
                :aria-label="t('deleteSkill')"
                @click="removeSkill(idx)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
            <DfTextarea
              v-if="openSkillEffects[stableRowKey(sk, 'skill')]"
              :model-value="sk.effect || ''"
              :rows="2"
              maxlength="500"
              :placeholder="t('skillEffectPlaceholder')"
              :aria-label="t('skillEffect')"
              class="rounded-lg p-2 text-xs"
              @update:model-value="sk.effect = String($event ?? '')"
            />
          </div>
        </div>
      </section>

      <!-- Background Story -->
      <div class="space-y-1">
        <div class="flex items-center justify-between text-xs">
          <label for="character-background" class="font-semibold text-[var(--text-secondary)]">{{ t('background') }} ({{ t('optional') }})</label>
          <span class="font-mono text-[11px] text-[var(--text-muted)]">{{ draft.background.length }} / 8000</span>
        </div>
        <DfTextarea
          id="character-background"
          v-model="draft.background"
          :rows="3"
          maxlength="8000"
          class="p-3 text-xs"
        />
      </div>
    </template>

    <PortraitPickerModal
      :open="portraitModalOpen"
      :character-name="draft.character_name"
      @close="portraitModalOpen = false"
      @select="draft.portrait = $event; portraitModalOpen = false"
    />
  </div>
</template>
