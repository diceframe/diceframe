<script setup lang="ts">
import { computed, ref } from 'vue'
import { Search, Sparkles, Wand2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { useAppLocale } from '@/lib/i18n'
import {
  backgroundFeatFieldPatch,
  pruneFeatChoiceAnswers,
  type BuilderChoicesCatalog,
  type BuilderInvocationOption,
  type BuilderInvocationSlot,
  type BuilderSpellOption,
} from './builderTypes'
import BuilderBackgroundFeatPicker from './BuilderBackgroundFeatPicker.vue'

const props = defineProps<{
  catalog: BuilderChoicesCatalog
  draft: Record<string, unknown>
}>()

const emit = defineEmits<{
  'set-field': [path: string, value: unknown]
  'apply-recommended-choices': []
  'apply-recommended-spells': []
}>()

const { t } = useAppLocale()
const spellQuery = ref('')
const activeSpell = ref<BuilderSpellOption | null>(null)
const invocationBindDraft = ref<Record<string, string>>({})
const strVal = (key: string) => String(props.draft[key] || '')
const arrVal = (key: string) => (Array.isArray(props.draft[key]) ? props.draft[key].map(String) : [])

function toggleRefList(key: string, refId: string, max: number, lockedRef = '') {
  const cur = arrVal(key)
  if (lockedRef && refId === lockedRef) return
  if (cur.includes(refId)) {
    emit('set-field', key, cur.filter(x => x !== refId))
    return
  }
  if (cur.length >= max) {
    const removableIdx = cur.findIndex(x => x !== lockedRef)
    const next = [...cur]
    if (removableIdx >= 0) next.splice(removableIdx, 1)
    next.push(refId)
    emit('set-field', key, next)
    return
  }
  emit('set-field', key, [...cur, refId])
}

function toggleClassSkill(refId: string) {
  const cur = arrVal('class_skill_refs')
  const max = props.catalog.class_skill_count
  let next: string[]
  if (cur.includes(refId)) {
    next = cur.filter(x => x !== refId)
  } else if (cur.length >= max) {
    next = [...cur.slice(1), refId]
  } else {
    next = [...cur, refId]
  }
  emit('set-field', 'class_skill_refs', next)
  if (next.includes(refId)) {
    const speciesSkills = arrVal('species_skill_refs')
    if (speciesSkills.includes(refId)) {
      emit('set-field', 'species_skill_refs', speciesSkills.filter(x => x !== refId))
    }
  }
}

function toggleSpeciesFeat(refId: string) {
  const cur = arrVal('species_feat_refs')
  const max = props.catalog.species_feat_count
  let next: string[]
  if (cur.includes(refId)) {
    next = cur.filter(x => x !== refId)
  } else if (cur.length >= max) {
    next = [...cur.slice(1), refId]
  } else {
    next = [...cur, refId]
  }
  emit('set-field', 'species_feat_refs', next)
  const backgroundFeat = String(props.draft.background_feat_ref || '')
    || props.catalog.default_background_feat_ref
  const pruned = pruneFeatChoiceAnswers(
    props.draft.feat_choice_answers,
    [...next, ...(backgroundFeat ? [backgroundFeat] : [])],
  )
  const current = props.draft.feat_choice_answers
  if (JSON.stringify(pruned) !== JSON.stringify(current && typeof current === 'object' && !Array.isArray(current) ? current : {})) {
    emit('set-field', 'feat_choice_answers', pruned)
  }
}

function speciesChoiceAns(choiceId: string): string {
  const bag = (props.draft.species_choice_answers && typeof props.draft.species_choice_answers === 'object'
    ? props.draft.species_choice_answers
    : {}) as Record<string, unknown>
  return String(bag[choiceId] || '')
}

function featAnswers(featRef: string, specId: string): string[] {
  const root = (props.draft.feat_choice_answers && typeof props.draft.feat_choice_answers === 'object'
    ? props.draft.feat_choice_answers
    : {}) as Record<string, Record<string, unknown>>
  const raw = root[featRef]?.[specId]
  return Array.isArray(raw) ? raw.map(String) : []
}

function toggleFeatAnswer(featRef: string, specId: string, val: string, max: number) {
  const cur = featAnswers(featRef, specId)
  const next = cur.includes(val) ? cur.filter(x => x !== val) : (cur.length >= max ? [...cur.slice(1), val] : [...cur, val])
  emit('set-field', `feat_choice_answers.${featRef}.${specId}`, next)
}

// Invocations / feature_choices
type InvEntry = { owner: string; feature_id: string; choice_id: string; selected_refs: Array<string | { ref: string; object_ref: string }> }
function currentFeatureChoices(): InvEntry[] {
  return Array.isArray(props.draft.feature_choices) ? (props.draft.feature_choices as InvEntry[]) : []
}

function slotSelections(slot: BuilderInvocationSlot): Array<string | { ref: string; object_ref: string }> {
  const found = currentFeatureChoices().find(
    r => r.owner === slot.owner && r.feature_id === slot.feature_id && r.choice_id === slot.choice_id,
  )
  return found?.selected_refs || []
}

function isInvSelected(slot: BuilderInvocationSlot, opt: BuilderInvocationOption): boolean {
  return slotSelections(slot).some(item => (typeof item === 'string' ? item : item.ref) === opt.value)
}

function invBindOf(opt: BuilderInvocationOption): string {
  return invocationBindDraft.value[opt.value]
    || String(opt.bind_options?.find(b => b.available !== false)?.value || '')
}

function toggleInvocation(slot: BuilderInvocationSlot, opt: BuilderInvocationOption) {
  const existing = slotSelections(slot)
  const existsIdx = existing.findIndex(item => (typeof item === 'string' ? item : item.ref) === opt.value)
  const nextSel = [...existing]
  if (existsIdx >= 0) {
    nextSel.splice(existsIdx, 1)
  } else {
    const objRef = opt.bind_options?.length ? invBindOf(opt) : ''
    const entry = objRef ? { ref: opt.value, object_ref: objRef } : opt.value
    if (nextSel.length >= slot.count) nextSel.shift()
    nextSel.push(entry)
  }
  const others = currentFeatureChoices().filter(
    r => !(r.owner === slot.owner && r.feature_id === slot.feature_id && r.choice_id === slot.choice_id),
  )
  const merged = nextSel.length
    ? [...others, { owner: slot.owner, feature_id: slot.feature_id, choice_id: slot.choice_id, selected_refs: nextSel }]
    : others
  emit('set-field', 'feature_choices', merged.length ? merged : undefined)
}

// Spells
type SpellListKey = 'cantrip' | 'spellbook' | 'prepared_spell'
const spellBag = computed<Record<string, unknown>>(() =>
  (props.draft.class_spell_choices && typeof props.draft.class_spell_choices === 'object'
    ? props.draft.class_spell_choices
    : {}) as Record<string, unknown>,
)

function selectedSpellRefs(key: SpellListKey): string[] {
  const refs = spellBag.value[`${key}_refs`]
  if (Array.isArray(refs)) return refs.map(String)
  const ids = spellBag.value[`${key}_ids`]
  return Array.isArray(ids) ? ids.map(id => `spell:${id}`) : []
}

function toggleSpell(key: SpellListKey, spell: BuilderSpellOption, max: number) {
  activeSpell.value = spell
  const cur = selectedSpellRefs(key)
  const next = cur.includes(spell.ref)
    ? cur.filter(r => r !== spell.ref)
    : (max > 0 && cur.length >= max ? [...cur.slice(1), spell.ref] : [...cur, spell.ref])
  const bag: Record<string, unknown> = { ...spellBag.value }
  delete bag[`${key}_ids`]
  bag[`${key}_refs`] = next
  if (key === 'spellbook') {
    bag.prepared_spell_refs = selectedSpellRefs('prepared_spell').filter(r => next.includes(r))
    delete bag.prepared_spell_ids
  }
  emit('set-field', 'class_spell_choices', bag)
}

const filteredLeveledSpells = computed(() => {
  const q = spellQuery.value.trim().toLowerCase()
  const list = props.catalog.class_spells?.leveled_spells || []
  if (!q) return list
  return list.filter(s => `${s.name} ${s.school || ''} ${s.id || ''}`.toLowerCase().includes(q))
})

const filteredCantrips = computed(() => {
  const q = spellQuery.value.trim().toLowerCase()
  const list = props.catalog.class_spells?.cantrips || []
  if (!q) return list
  return list.filter(s => `${s.name} ${s.school || ''} ${s.id || ''}`.toLowerCase().includes(q))
})

function humanizeSlug(slug: string): string {
  const key = `dossierTerm_${slug.split(':').at(-1) || slug}`
  const tr = t(key)
  return tr !== key ? tr : (slug.split(':').at(-1) || slug).replaceAll('_', ' ')
}
</script>

<template>
  <div class="space-y-4">
    <!-- Top One-Click Fill Banner -->
    <div class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--accent-border)]/60 bg-[var(--accent-soft)]/25 px-3.5 py-2.5">
      <p class="text-xs text-[var(--text-secondary)]">{{ t('builderStep3Hint') }}</p>
      <DfButton size="xs" variant="accent-soft" @click="emit('apply-recommended-choices')">
        <Sparkles class="h-3.5 w-3.5" /><span>{{ t('builderAutoFillRecommended') }}</span>
      </DfButton>
    </div>

    <!-- Species Size & Species Lineage/Choices -->
    <section v-if="catalog.species_sizes.length > 1" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2">
      <h4 class="text-xs font-semibold text-[var(--text-primary)]">{{ t('dossierSize') }} *</h4>
      <div class="flex flex-wrap gap-2">
        <button
          v-for="sz in catalog.species_sizes"
          :key="sz"
          type="button"
          class="h-8 px-3 rounded-lg border text-xs cursor-pointer"
          :class="strVal('species_size') === sz ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
          @click="emit('set-field', 'species_size', sz)"
        >
          {{ humanizeSlug(sz) }}
        </button>
      </div>
    </section>

    <section
      v-for="spChoice in catalog.species_choices"
      :key="spChoice.id"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2"
    >
      <h4 class="text-xs font-semibold text-[var(--text-primary)]">{{ spChoice.name || humanizeSlug(spChoice.id) }} *</h4>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="optId in (spChoice.option_ids || spChoice.option_refs || [])"
          :key="optId"
          type="button"
          class="px-2.5 py-1.5 rounded-lg border text-xs cursor-pointer"
          :class="speciesChoiceAns(spChoice.id) === optId ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
          @click="emit('set-field', `species_choice_answers.${spChoice.id}`, optId)"
        >
          {{ humanizeSlug(optId) }}
        </button>
      </div>
    </section>

    <!-- Species Feats -->
    <section v-if="catalog.species_feat_count > 0" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2">
      <div class="flex items-center justify-between text-xs">
        <h4 class="font-semibold text-[var(--text-primary)]">{{ t('builderSpeciesFeats') }} *</h4>
        <span class="font-mono text-[var(--text-muted)]">{{ arrVal('species_feat_refs').length }} / {{ catalog.species_feat_count }}</span>
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="opt in catalog.species_feats"
          :key="opt.ref"
          type="button"
          :data-testid="`species-feat-${opt.ref}`"
          class="px-2.5 py-1.5 rounded-lg border text-xs cursor-pointer"
          :class="arrVal('species_feat_refs').includes(opt.ref) ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
          @click="toggleSpeciesFeat(opt.ref)"
        >
          {{ opt.name }}
        </button>
      </div>
    </section>

    <BuilderBackgroundFeatPicker
      v-if="catalog.origin_feats.length" :catalog="catalog" :draft="draft"
      @select="(ref) => { for (const [key, value] of Object.entries(backgroundFeatFieldPatch(props.draft, props.catalog, ref))) emit('set-field', key, value) }"
    />

    <!-- Feat Sub-Choices -->
    <section
      v-for="entry in catalog.feat_choices"
      :key="entry.feat_ref"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-3"
    >
      <h4 class="text-xs font-semibold text-[var(--accent-strong)]">{{ entry.name }}</h4>
      <div v-for="spec in entry.specs" :key="spec.id" class="space-y-1.5">
        <div class="flex items-center justify-between text-xs">
          <span class="font-medium text-[var(--text-primary)]">{{ spec.name }} *</span>
          <span class="font-mono text-[var(--text-muted)]">{{ featAnswers(entry.feat_ref, spec.id).length }} / {{ spec.count }}</span>
        </div>
        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="opt in spec.options"
            :key="opt.value"
            type="button"
            :disabled="opt.available === false"
            class="px-2.5 py-1 rounded-lg border text-xs cursor-pointer disabled:opacity-40"
            :class="featAnswers(entry.feat_ref, spec.id).includes(opt.value) ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
            @click="toggleFeatAnswer(entry.feat_ref, spec.id, opt.value, spec.count)"
          >
            {{ opt.name }}
          </button>
        </div>
      </div>
    </section>

    <!-- Class Skills / Species Skills / Class Tools -->
    <section v-if="catalog.class_skill_count > 0" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2">
      <div class="flex items-center justify-between text-xs">
        <h4 class="font-semibold text-[var(--text-primary)]">{{ t('builderClassSkills') }} *</h4>
        <span class="font-mono text-[var(--text-muted)]">{{ arrVal('class_skill_refs').length }} / {{ catalog.class_skill_count }}</span>
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="opt in catalog.class_skills"
          :key="opt.ref"
          type="button"
          :data-testid="`class-skill-${opt.ref}`"
          class="px-2.5 py-1 rounded-lg border text-xs cursor-pointer"
          :class="arrVal('class_skill_refs').includes(opt.ref) ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
          @click="toggleClassSkill(opt.ref)"
        >
          {{ opt.name }}
        </button>
      </div>
    </section>

    <section v-if="catalog.species_skill_count > 0" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2">
      <div class="flex items-center justify-between text-xs">
        <h4 class="font-semibold text-[var(--text-primary)]">{{ t('builderSpeciesSkills') }} *</h4>
        <span class="font-mono text-[var(--text-muted)]">{{ arrVal('species_skill_refs').length }} / {{ catalog.species_skill_count }}</span>
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="opt in catalog.species_skills"
          :key="opt.ref"
          type="button"
          class="px-2.5 py-1 rounded-lg border text-xs cursor-pointer"
          :class="arrVal('species_skill_refs').includes(opt.ref) ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
          @click="toggleRefList('species_skill_refs', opt.ref, catalog.species_skill_count)"
        >
          {{ opt.name }}
        </button>
      </div>
    </section>

    <section v-if="catalog.class_tool_count > 0" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2">
      <div class="flex items-center justify-between text-xs">
        <h4 class="font-semibold text-[var(--text-primary)]">{{ t('builderClassTools') }} *</h4>
        <span class="font-mono text-[var(--text-muted)]">{{ arrVal('class_tool_refs').length }} / {{ catalog.class_tool_count }}</span>
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="opt in catalog.class_tools"
          :key="opt.ref"
          type="button"
          class="px-2.5 py-1 rounded-lg border text-xs cursor-pointer"
          :class="arrVal('class_tool_refs').includes(opt.ref) ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
          @click="toggleRefList('class_tool_refs', opt.ref, catalog.class_tool_count)"
        >
          {{ opt.name }}
        </button>
      </div>
    </section>

    <!-- Invocation / Feature Choices -->
    <section
      v-for="slot in catalog.invocation_choices"
      :key="slot.id"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2.5"
    >
      <div class="flex items-center justify-between text-xs">
        <h4 class="font-semibold text-[var(--text-primary)]">{{ slot.name || t('builderInvocationsTitle') }} *</h4>
        <span class="font-mono text-[var(--text-muted)]">{{ slotSelections(slot).length }} / {{ slot.count }}</span>
      </div>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <div
          v-for="opt in slot.options"
          :key="opt.value"
          class="rounded-xl border p-2.5 space-y-1.5"
          :class="isInvSelected(slot, opt) ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/30' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]'"
        >
          <div class="flex items-center justify-between gap-2">
            <strong class="text-xs text-[var(--text-primary)]">{{ opt.name }}</strong>
            <DfButton size="xs" :variant="isInvSelected(slot, opt) ? 'accent-soft' : 'outline'" :disabled="opt.available === false" @click="toggleInvocation(slot, opt)">
              {{ isInvSelected(slot, opt) ? t('selected') : t('select') }}
            </DfButton>
          </div>
          <p v-if="opt.description" class="text-[11px] text-[var(--text-muted)]">{{ opt.description }}</p>
          <select
            v-if="opt.bind_options?.length"
            :value="invBindOf(opt)"
            class="h-7 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-[11px] text-[var(--text-primary)]"
            @change="invocationBindDraft[opt.value] = ($event.target as HTMLSelectElement).value"
          >
            <option v-for="b in opt.bind_options" :key="b.value" :value="b.value" :disabled="b.available === false">{{ b.name }}</option>
          </select>
        </div>
      </div>
    </section>

    <!-- Spells (Cantrips, Spellbook, Prepared Spells) -->
    <section v-if="catalog.class_spells" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-3" data-testid="builder-spells-section">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="text-xs font-semibold text-[var(--text-primary)] inline-flex items-center gap-1.5">
          <Wand2 class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('dossierTabSpells') }}
        </h4>
        <div class="flex flex-wrap items-center gap-2 w-full sm:w-auto">
          <div class="relative flex-1 min-w-[140px] sm:w-44 sm:flex-none">
            <Search class="h-3.5 w-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--text-muted)]" />
            <DfInput v-model="spellQuery" :placeholder="t('search')" class="pl-7 h-7 text-xs" />
          </div>
          <DfButton size="xs" variant="accent-soft" @click="emit('apply-recommended-spells')">
            <Sparkles class="h-3 w-3" /><span>{{ t('builderApplyRecommendedSpells') }}</span>
          </DfButton>
        </div>
      </div>

      <p v-if="activeSpell && (activeSpell.description || activeSpell.school)" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/90 px-2.5 py-1.5 text-[11px] text-[var(--text-secondary)] leading-relaxed">
        <strong class="text-[var(--text-primary)] mr-1.5">{{ activeSpell.name }}</strong>
        <span v-if="activeSpell.school" class="text-[var(--accent-strong)] mr-1.5">[{{ activeSpell.school }}]</span>
        <span>{{ activeSpell.description }}</span>
      </p>

      <div v-if="catalog.class_spells.requirements.cantrip_count > 0" class="space-y-1.5">
        <div class="flex items-center justify-between text-xs">
          <span class="font-medium text-[var(--text-primary)]">{{ t('dossierCantrips') }} *</span>
          <span class="font-mono text-[var(--text-muted)]">{{ selectedSpellRefs('cantrip').length }} / {{ catalog.class_spells.requirements.cantrip_count }}</span>
        </div>
        <div class="flex flex-wrap gap-1.5 lg:max-h-40 lg:overflow-y-auto pr-1">
          <button
            v-for="sp in filteredCantrips"
            :key="sp.ref"
            type="button"
            :title="sp.description || sp.school || sp.name"
            class="px-2.5 py-1 rounded-lg border text-xs cursor-pointer"
            :class="selectedSpellRefs('cantrip').includes(sp.ref) ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
            @click="toggleSpell('cantrip', sp, catalog.class_spells.requirements.cantrip_count)"
          >
            {{ sp.name }}
          </button>
        </div>
      </div>

      <div v-if="catalog.class_spells.requirements.spellbook_minimum > 0" class="space-y-1.5">
        <div class="flex items-center justify-between text-xs">
          <span class="font-medium text-[var(--text-primary)]">{{ t('builderSpellbookTitle') }} *</span>
          <span class="font-mono text-[var(--text-muted)]">{{ selectedSpellRefs('spellbook').length }} / {{ catalog.class_spells.requirements.spellbook_minimum }}</span>
        </div>
        <div class="flex flex-wrap gap-1.5 lg:max-h-44 lg:overflow-y-auto pr-1">
          <button
            v-for="sp in filteredLeveledSpells"
            :key="`sb-${sp.ref}`"
            type="button"
            :title="sp.description || sp.school || sp.name"
            class="px-2.5 py-1 rounded-lg border text-xs cursor-pointer"
            :class="selectedSpellRefs('spellbook').includes(sp.ref) ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
            @click="toggleSpell('spellbook', sp, 0)"
          >
            {{ sp.name }}
          </button>
        </div>
      </div>

      <div v-if="catalog.class_spells.requirements.prepared_spell_count > 0" class="space-y-1.5">
        <div class="flex items-center justify-between text-xs">
          <span class="font-medium text-[var(--text-primary)]">{{ t('dossierPreparedSpells') }} *</span>
          <span class="font-mono text-[var(--text-muted)]">{{ selectedSpellRefs('prepared_spell').length }} / {{ catalog.class_spells.requirements.prepared_spell_count }}</span>
        </div>
        <div class="flex flex-wrap gap-1.5 lg:max-h-44 lg:overflow-y-auto pr-1">
          <button
            v-for="sp in (catalog.class_spells.requirements.spellbook_minimum > 0
              ? filteredLeveledSpells.filter(s => selectedSpellRefs('spellbook').includes(s.ref))
              : filteredLeveledSpells)"
            :key="`prep-${sp.ref}`"
            type="button"
            :title="sp.description || sp.school || sp.name"
            class="px-2.5 py-1 rounded-lg border text-xs cursor-pointer"
            :class="selectedSpellRefs('prepared_spell').includes(sp.ref) ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
            @click="toggleSpell('prepared_spell', sp, catalog.class_spells.requirements.prepared_spell_count)"
          >
            {{ sp.name }}
          </button>
        </div>
      </div>
    </section>

    <!-- Starting Equipment Packages -->
    <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
      <section v-if="catalog.equipment_packages.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2">
        <h4 class="text-xs font-semibold text-[var(--text-primary)]">{{ t('builderClassEquipment') }} *</h4>
        <div class="space-y-1.5">
          <button
            v-for="pkg in catalog.equipment_packages"
            :key="pkg.ref"
            type="button"
            class="w-full rounded-xl border px-3 py-2 text-left text-xs cursor-pointer"
            :class="strVal('equipment_package_ref') === pkg.ref ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
            @click="emit('set-field', 'equipment_package_ref', pkg.ref)"
          >
            <div>{{ pkg.name }}</div>
            <p v-if="pkg.description" class="text-[11px] font-normal text-[var(--text-muted)] mt-0.5">{{ pkg.description }}</p>
          </button>
        </div>
      </section>

      <section v-if="catalog.background_equipment_packages.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2">
        <h4 class="text-xs font-semibold text-[var(--text-primary)]">{{ t('builderBgEquipment') }} *</h4>
        <div class="space-y-1.5">
          <button
            v-for="pkg in catalog.background_equipment_packages"
            :key="pkg.ref"
            type="button"
            class="w-full rounded-xl border px-3 py-2 text-left text-xs cursor-pointer"
            :class="strVal('background_equipment_package_ref') === pkg.ref ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
            @click="emit('set-field', 'background_equipment_package_ref', pkg.ref)"
          >
            <div>{{ pkg.name }}</div>
            <p v-if="pkg.description" class="text-[11px] font-normal text-[var(--text-muted)] mt-0.5">{{ pkg.description }}</p>
          </button>
        </div>
      </section>
    </div>

    <!-- Languages (3 including Common) -->
    <section v-if="catalog.languages.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2">
      <div class="flex items-center justify-between text-xs">
        <h4 class="font-semibold text-[var(--text-primary)]">{{ t('dossierProfLanguages') }} *</h4>
        <span class="font-mono text-[var(--text-muted)]">{{ arrVal('language_refs').length }} / 3</span>
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="lang in catalog.languages"
          :key="lang.ref"
          type="button"
          class="px-2.5 py-1 rounded-lg border text-xs cursor-pointer"
          :class="arrVal('language_refs').includes(lang.ref) ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
          @click="toggleRefList('language_refs', lang.ref, 3, 'language:common')"
        >
          {{ lang.name }}
        </button>
      </div>
    </section>
  </div>
</template>
