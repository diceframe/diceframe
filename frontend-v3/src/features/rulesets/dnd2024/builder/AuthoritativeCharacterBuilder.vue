<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ArrowLeft, ArrowRight, RefreshCw, Sparkles, Undo2, Redo2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { charactersApi } from '@/api/endpoints'
import type { CharacterPortrait } from '@/api/types'
import { builderContextErrorPayload, isBuilderContextStaleError } from '@/features/create/useCreationPreview'
import { withBuilderContextId } from '@/features/rulesets/builderHelper'
import {
  formatWorkbenchError,
  getDraftPath,
  useCharacterWorkbench,
  type AbilityKey,
  type AbilityRoll,
  type ContentLocale,
  type PersonaSlotKey,
} from '@/features/rulesets/workbench'
import { useAppLocale } from '@/lib/i18n'
import BuilderIdentityStep from './BuilderIdentityStep.vue'
import BuilderAbilitiesStep from './BuilderAbilitiesStep.vue'
import BuilderProficienciesStep from './BuilderProficienciesStep.vue'
import BuilderReviewAndPersonaStep from './BuilderReviewAndPersonaStep.vue'
import BuilderPreviewSidebar from './BuilderPreviewSidebar.vue'
import {
  backgroundSwitchPatch,
  classSwitchPatch,
  emptyBuilderChoices,
  parseBuilderChoicesResponse,
  presetDraftPatch,
  speciesSwitchPatch,
  type BuilderChoicesCatalog,
  type BuilderMode,
  type BuilderQuickPreset,
  type BuilderStep,
} from './builderTypes'

const props = withDefaults(defineProps<{
  ruleId: string
  language?: string
  initialName?: string
  initialBackground?: string
  initialPortrait?: CharacterPortrait | null
  showTargetLevel?: boolean
  builderContextId?: string
}>(), {
  language: 'zh-CN',
  initialName: '',
  initialBackground: '',
  initialPortrait: null,
  showTargetLevel: false,
  builderContextId: '',
})

const emit = defineEmits<{
  submit: [character: Record<string, unknown>, options?: { targetLevel?: number }]
  cancel: []
  'context-stale': [payload: Record<string, unknown>]
}>()

const { t } = useAppLocale()
const contentLocale: ContentLocale = props.language.toLowerCase().startsWith('zh') ? 'zh-CN' : 'en'

const wb = useCharacterWorkbench({
  ruleId: props.ruleId,
  mode: 'creation',
  contentLocale,
  scope: `create-${Date.now().toString(36)}`,
  storage: null,
  migrateLegacy: false,
  debounceMs: 120,
})

if (props.initialName) wb.setDraftField('name', props.initialName)
if (props.initialBackground) wb.setPersonaField('backstory', props.initialBackground)

const mode = ref<BuilderMode>('guided')
const step = ref<BuilderStep>(1)
const mobilePane = ref<'edit' | 'preview'>('edit')
const catalog = ref<BuilderChoicesCatalog>(emptyBuilderChoices())
const catalogLoading = ref(false)
const selectedPresetId = ref('')
const portrait = ref<CharacterPortrait | null>(props.initialPortrait ? { ...props.initialPortrait } : null)
const voiceProfile = ref('')
const targetLevel = ref(1)
const submitting = ref(false)
const localError = ref('')
let choicesSeq = 0
let lastCatalogKey = ''

const draftObj = computed<Record<string, unknown>>(() => wb.draft.value)
const issues = computed(() => wb.issues.value || [])
const isReady = computed(() => wb.readiness.value === 'ready' && wb.evaluationStatus.value === 'fresh')
const abilityMethod = computed(() => String(getDraftPath(draftObj.value, 'ability_method') || 'standard_array'))
const baseAbilities = computed<Record<string, number>>(() => {
  const raw = getDraftPath(draftObj.value, 'base_abilities')
  return raw && typeof raw === 'object' ? (raw as Record<string, number>) : {}
})
const backgroundBonuses = computed<Record<string, number>>(() => {
  const raw = getDraftPath(draftObj.value, 'background_ability_bonuses')
  return raw && typeof raw === 'object' ? (raw as Record<string, number>) : {}
})
const abilityRoll = computed<AbilityRoll | null>(() => {
  const raw = getDraftPath(draftObj.value, 'ability_roll')
  return raw && typeof raw === 'object' ? (raw as AbilityRoll) : null
})
const personaObj = computed<Record<string, string>>(() => {
  const raw = getDraftPath(draftObj.value, 'persona')
  return raw && typeof raw === 'object' ? (raw as Record<string, string>) : {}
})
const fightingStyleRef = computed(() => {
  const raw = getDraftPath(draftObj.value, 'class_feature_feat_choices.fighting_style')
  return typeof raw === 'string' ? raw : ''
})

const stepItems = computed<Array<{ id: BuilderStep; label: string }>>(() => [
  { id: 1, label: t('builderStepIdentity') },
  { id: 2, label: t('builderStepAbilities') },
  { id: 3, label: t('builderStepProficiencies') },
  { id: 4, label: t('builderStepReview') },
])

const catalogWatchKey = computed(() => [
  String(draftObj.value.class_ref || ''),
  String(draftObj.value.species_ref || ''),
  String(draftObj.value.background_ref || ''),
  JSON.stringify(draftObj.value.species_feat_refs || []),
  String(draftObj.value.background_feat_ref || ''),
].join('|'))

async function refreshCatalog(): Promise<void> {
  const seq = ++choicesSeq
  const requestedClassRef = String(draftObj.value.class_ref || '')
  lastCatalogKey = catalogWatchKey.value
  catalogLoading.value = true
  try {
    const res = await charactersApi.builderChoices(props.ruleId, withBuilderContextId(draftObj.value, props.builderContextId), contentLocale)
    if (seq === choicesSeq && String(draftObj.value.class_ref || '') === requestedClassRef) {
      const parsed = parseBuilderChoicesResponse(res)
      catalog.value = parsed
      if (!parsed.fighting_styles.length && draftObj.value.class_feature_feat_choices !== undefined) {
        wb.patchDraft({ class_feature_feat_choices: undefined }, { recordHistory: false })
      }
    }
  } catch (err) {
    if (seq === choicesSeq) {
      if (isBuilderContextStaleError(err)) emit('context-stale', builderContextErrorPayload(err))
      lastCatalogKey = ''
      localError.value = err instanceof Error ? err.message : String(err)
    }
  } finally {
    if (seq === choicesSeq) catalogLoading.value = false
  }
}

watch(catalogWatchKey, (nextKey) => {
  if (nextKey === lastCatalogKey) return
  void refreshCatalog()
})

onMounted(() => { void refreshCatalog() })

function recommendedBonusesFromCatalog(): Record<string, number> {
  const allowed = catalog.value.background_bonus_ability_refs
    .map(r => (r.includes(':') ? r.split(':').at(-1) || '' : r).toLowerCase())
    .filter(Boolean)
  allowed.sort((a, b) => Number(baseAbilities.value[b] || 0) - Number(baseAbilities.value[a] || 0))
  return allowed.length >= 2 ? { [allowed[0]!]: 2, [allowed[1]!]: 1 } : {}
}

async function handleSelectClass(refId: string) {
  selectedPresetId.value = ''
  wb.patchDraft(classSwitchPatch(refId))
  await refreshCatalog()
  const rec = catalog.value.recommended_base_abilities
  if (Object.keys(rec).length >= 6 && Object.keys(baseAbilities.value).length === 0) {
    wb.patchDraft({ base_abilities: { ...rec } })
  }
  applyRecommendedSpells()
}

async function handleSelectSpecies(refId: string) {
  selectedPresetId.value = ''
  wb.patchDraft(speciesSwitchPatch(refId))
  await refreshCatalog()
  if (catalog.value.species_sizes.length === 1) {
    wb.setDraftField('species_size', catalog.value.species_sizes[0])
  }
}

function handleSelectFightingStyle(refId: string | undefined) {
  wb.patchDraft({ class_feature_feat_choices: refId ? { fighting_style: refId } : undefined })
}

async function handleSelectBackground(refId: string) {
  selectedPresetId.value = ''
  wb.patchDraft(backgroundSwitchPatch(refId))
  await refreshCatalog()
  const bonuses = recommendedBonusesFromCatalog()
  if (Object.keys(bonuses).length) wb.setDraftField('background_ability_bonuses', bonuses)
}

async function handleApplyPreset(preset: BuilderQuickPreset) {
  selectedPresetId.value = preset.id
  wb.patchDraft(presetDraftPatch(draftObj.value, preset, contentLocale))
  await refreshCatalog()
  if (mode.value === 'quick') step.value = 4
}

function applyRecommendedSpells() {
  const rec = catalog.value.recommended_class_spells
  if (!rec || !catalog.value.class_spells) return
  const next: Record<string, unknown> = {}
  if (Array.isArray(rec.cantrip_ids)) next.cantrip_refs = rec.cantrip_ids.map(id => (id.startsWith('spell:') ? id : `spell:${id}`))
  if (Array.isArray(rec.spellbook_ids)) next.spellbook_refs = rec.spellbook_ids.map(id => (id.startsWith('spell:') ? id : `spell:${id}`))
  if (Array.isArray(rec.prepared_spell_ids)) next.prepared_spell_refs = rec.prepared_spell_ids.map(id => (id.startsWith('spell:') ? id : `spell:${id}`))
  if (Object.keys(next).length) wb.setDraftField('class_spell_choices', next)
}

async function handleApplyRecommendedChoices() {
  const c = catalog.value
  const patch: Record<string, unknown> = {}
  if (c.species_feat_count > 0 && !(Array.isArray(draftObj.value.species_feat_refs) && draftObj.value.species_feat_refs.length)) {
    const bgFeat = String(draftObj.value.background_feat_ref || '') || c.default_background_feat_ref
    const firstFeat = (c.species_feats.find(f => f.ref !== bgFeat) || c.species_feats[0])?.ref
    if (firstFeat) {
      wb.setDraftField('species_feat_refs', [firstFeat])
      await refreshCatalog()
    }
  }
  const latest = catalog.value
  const spSkills = latest.species_skills.slice(0, latest.species_skill_count).map(i => i.ref)
  const clsSkills = latest.class_skills.filter(i => !spSkills.includes(i.ref)).slice(0, latest.class_skill_count).map(i => i.ref)
  if (latest.species_skill_count > 0) patch.species_skill_refs = spSkills
  if (latest.class_skill_count > 0) patch.class_skill_refs = clsSkills
  if (latest.class_tool_count > 0) patch.class_tool_refs = latest.class_tools.slice(0, latest.class_tool_count).map(i => i.ref)
  if (!draftObj.value.species_size && latest.species_sizes.length) patch.species_size = latest.species_sizes[0]
  const spAns: Record<string, string> = { ...((draftObj.value.species_choice_answers as Record<string, string>) || {}) }
  for (const ch of latest.species_choices) {
    if (!spAns[ch.id]) {
      const first = (ch.option_ids || ch.option_refs || [])[0]
      if (first) spAns[ch.id] = first
    }
  }
  patch.species_choice_answers = spAns

  const featAns: Record<string, Record<string, string[]>> = { ...((draftObj.value.feat_choice_answers as Record<string, Record<string, string[]>>) || {}) }
  for (const entry of latest.feat_choices) {
    const bag = { ...(featAns[entry.feat_ref] || {}) }
    for (const spec of entry.specs) {
      if ((bag[spec.id] || []).length !== spec.count) {
        bag[spec.id] = spec.options.filter(o => o.available !== false).slice(0, spec.count).map(o => o.value)
      }
    }
    featAns[entry.feat_ref] = bag
  }
  patch.feat_choice_answers = featAns

  if (!draftObj.value.equipment_package_ref && latest.equipment_packages[0]?.ref) {
    patch.equipment_package_ref = latest.equipment_packages[0].ref
  }
  if (!draftObj.value.background_equipment_package_ref && latest.background_equipment_packages[0]?.ref) {
    patch.background_equipment_package_ref = latest.background_equipment_packages[0].ref
  }
  if (latest.languages.length) {
    const refs = latest.languages.map(l => l.ref)
    const common = refs.includes('language:common') ? ['language:common'] : []
    patch.language_refs = [...common, ...refs.filter(r => r !== 'language:common')].slice(0, 3)
  }
  if (latest.invocation_choices.length) {
    patch.feature_choices = latest.invocation_choices.map(slot => ({
      owner: slot.owner,
      feature_id: slot.feature_id,
      choice_id: slot.choice_id,
      selected_refs: slot.options.filter(o => o.available !== false).slice(0, slot.count).map(o => {
        const bind = o.bind_options?.find(b => b.available !== false)?.value
        return bind ? { ref: o.value, object_ref: bind } : o.value
      }),
    }))
  }
  wb.patchDraft(patch)
  applyRecommendedSpells()
}

function handleSetMethod(methodId: string) {
  if (methodId === 'point_buy') {
    wb.patchDraft({ ability_method: 'point_buy', base_abilities: { str: 8, dex: 8, con: 8, int: 8, wis: 8, cha: 8 } })
  } else if (methodId === 'standard_array') {
    const rec = catalog.value.recommended_base_abilities
    wb.patchDraft({
      ability_method: 'standard_array',
      base_abilities: Object.keys(rec).length >= 6 ? { ...rec } : { str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 },
    })
  } else {
    wb.setDraftField('ability_method', methodId)
  }
}

function handleSetAllBaseAbilities(scores: Record<AbilityKey, number>) {
  wb.setDraftField('base_abilities', scores)
}

async function handleRoll() {
  localError.value = ''
  const res = await wb.rollAbilities({ confirmReplaceAdjusted: true })
  if (res.status === 'failed' && res.error) {
    localError.value = formatWorkbenchError(t, res.error)
  }
}

async function handleCommit() {
  if (submitting.value) return
  submitting.value = true
  localError.value = ''
  try {
    await wb.flushScheduled()
    const res = await wb.commit()
    if (!res) {
      if (wb.lastError.value) localError.value = formatWorkbenchError(t, wb.lastError.value)
      step.value = 4
      return
    }
    const char = res.character || {}
    emit('submit', {
      ...char,
      character_name: String(char.character_name || char.name || getDraftPath(draftObj.value, 'name') || ''),
      ruleset_character: char.ruleset_character || char,
      ...(portrait.value ? { portrait: portrait.value } : {}),
      ...(voiceProfile.value ? { voice_profile: voiceProfile.value } : {}),
    }, { targetLevel: targetLevel.value })
  } finally {
    submitting.value = false
  }
}

const errorMessageText = computed(() =>
  localError.value || (wb.lastError.value ? formatWorkbenchError(t, wb.lastError.value) : ''),
)
</script>

<template>
  <div class="space-y-3 text-xs" data-testid="authoritative-character-builder">
    <!-- Top Mode & Step Rail -->
    <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[var(--border-subtle)]">
      <div class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 gap-1">
        <button
          v-for="m in (['quick', 'guided', 'expert'] as const)"
          :key="m"
          type="button"
          :data-testid="`builder-mode-${m}`"
          class="h-7 px-2.5 rounded-lg text-[11.5px] font-semibold cursor-pointer transition-colors"
          :class="mode === m ? 'bg-[var(--bg-active)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
          @click="mode = m"
        >
          {{ m === 'quick' ? t('builderModeQuick') : m === 'guided' ? t('builderModeGuided') : t('builderModeExpert') }}
        </button>
      </div>

      <div class="flex items-center gap-1.5">
        <DfButton size="xs" variant="ghost" :disabled="!wb.canUndoDraft.value" :title="t('undo')" @click="wb.undoDraft()">
          <Undo2 class="h-3.5 w-3.5" />
        </DfButton>
        <DfButton size="xs" variant="ghost" :disabled="!wb.canRedoDraft.value" :title="t('redo')" @click="wb.redoDraft()">
          <Redo2 class="h-3.5 w-3.5" />
        </DfButton>
        <DfButton size="xs" variant="ghost" :loading="wb.planStatus.value === 'loading' || catalogLoading" :title="t('refresh')" :aria-label="t('refresh')" @click="wb.refresh(); refreshCatalog()">
          <RefreshCw class="h-3.5 w-3.5" />
        </DfButton>
      </div>
    </div>

    <!-- Step Progress Rail (Guided / Quick mode) -->
    <div v-if="mode !== 'expert'" class="grid grid-cols-2 sm:grid-cols-4 gap-1.5">
      <button
        v-for="s in stepItems"
        :key="s.id"
        type="button"
        :data-testid="`builder-step-${s.id}`"
        class="h-8 rounded-xl border px-2 text-[11.5px] font-semibold transition-colors cursor-pointer truncate"
        :class="step === s.id
          ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 text-[var(--text-secondary)] hover:border-[var(--accent-border)]'"
        @click="step = s.id"
      >
        {{ s.id }}. {{ s.label }}
      </button>
    </div>

    <!-- Mobile Edit / Live Preview Switcher -->
    <div class="grid grid-cols-2 gap-1.5 lg:hidden">
      <DfButton size="xs" :variant="mobilePane === 'edit' ? 'accent-soft' : 'outline'" @click="mobilePane = 'edit'">{{ t('edit') }}</DfButton>
      <DfButton size="xs" :variant="mobilePane === 'preview' ? 'accent-soft' : 'outline'" @click="mobilePane = 'preview'">{{ t('mobilePreviewTab') }}</DfButton>
    </div>

    <!-- Main 2-Column Workspace: Builder Steps + Sticky Live Preview -->
    <div class="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_270px] gap-4 min-h-0">
      <div class="space-y-4 lg:max-h-[max(16rem,min(52vh,calc(88vh-22rem)))] lg:overflow-y-auto lg:pr-1" :class="mobilePane === 'preview' ? 'hidden lg:block' : ''">
        <BuilderIdentityStep
          v-if="mode === 'expert' || step === 1"
          :rule-id="ruleId"
          :language="language"
          :mode="mode"
          :catalog="catalog"
          :name="String(draftObj.name || '')"
          :alignment="String(draftObj.alignment || 'neutral')"
          :class-ref="String(draftObj.class_ref || '')"
          :species-ref="String(draftObj.species_ref || '')"
          :background-ref="String(draftObj.background_ref || '')"
          :fighting-style-ref="fightingStyleRef"
          :selected-preset-id="selectedPresetId"
          :portrait="portrait"
          :voice-profile="voiceProfile"
          :target-level="targetLevel"
          :show-target-level="showTargetLevel"
          :loading="catalogLoading"
          @update:name="wb.setDraftField('name', $event)"
          @update:alignment="wb.setDraftField('alignment', $event)"
          @update:portrait="portrait = $event"
          @update:voice-profile="voiceProfile = $event"
          @update:target-level="targetLevel = $event"
          @select-class="handleSelectClass"
          @select-species="handleSelectSpecies"
          @select-background="handleSelectBackground"
          @select-fighting-style="handleSelectFightingStyle"
          @apply-preset="handleApplyPreset"
        />

        <BuilderAbilitiesStep
          v-if="mode === 'expert' || step === 2"
          :ability-requirement="wb.abilityRequirement.value"
          :ability-method="abilityMethod"
          :base-abilities="baseAbilities"
          :background-bonuses="backgroundBonuses"
          :background-allowed-refs="catalog.background_bonus_ability_refs"
          :ability-roll="abilityRoll"
          :ability-roll-state="wb.abilityRollState.value"
          :is-rolling="wb.isRolling.value"
          @set-method="handleSetMethod"
          @set-base-ability="(k, v) => wb.setBaseAbility(k, v)"
          @set-all-base-abilities="handleSetAllBaseAbilities"
          @set-background-bonuses="wb.setDraftField('background_ability_bonuses', $event)"
          @apply-recommended="wb.assignRecommendedAbilities()"
          @roll="handleRoll"
          @use-manual-roll="wb.abandonRollRecord()"
        />

        <BuilderProficienciesStep
          v-if="mode === 'expert' || step === 3"
          :catalog="catalog"
          :draft="draftObj"
          @set-field="(p, v) => wb.setDraftField(p, v)"
          @apply-recommended-choices="handleApplyRecommendedChoices"
          @apply-recommended-spells="applyRecommendedSpells"
        />

        <BuilderReviewAndPersonaStep
          v-if="mode === 'expert' || step === 4"
          :persona-requirement="wb.personaRequirement.value"
          :persona="personaObj"
          :issues="issues"
          :is-ready="isReady"
          @set-persona="(slot: PersonaSlotKey, val: string) => wb.setPersonaField(slot, val)"
          @jump-step="(targetStep) => { step = targetStep }"
        />

        <p v-if="errorMessageText" class="rounded-lg border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-2.5 text-[11px] text-[var(--danger)]">
          {{ errorMessageText }}
        </p>
      </div>

      <div class="lg:max-h-[max(16rem,min(52vh,calc(88vh-22rem)))]" :class="mobilePane === 'edit' ? 'hidden lg:block' : ''">
        <BuilderPreviewSidebar
          :sheet="wb.evaluation.value?.sheet || null"
          :is-ready="isReady"
          :evaluation-status="wb.evaluationStatus.value"
          :issue-count="issues.length"
        />
      </div>
    </div>

    <!-- Footer Navigation & Commit -->
    <div class="sticky bottom-0 z-10 -mx-5 -mb-5 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-5 py-3">
      <div class="flex items-center gap-2">
        <DfButton variant="ghost" @click="emit('cancel')">{{ t('cancel') }}</DfButton>
        <DfButton v-if="mode !== 'expert' && step > 1" size="sm" variant="outline" @click="step = (step - 1) as BuilderStep">
          <ArrowLeft class="h-3.5 w-3.5" /><span>{{ t('previous') }}</span>
        </DfButton>
      </div>

      <div class="flex items-center gap-2">
        <DfButton v-if="mode !== 'expert' && step < 4" size="sm" variant="accent-soft" @click="step = (step + 1) as BuilderStep">
          <span>{{ t('next') }}</span><ArrowRight class="h-3.5 w-3.5" />
        </DfButton>
        <DfButton variant="primary" :loading="submitting" :disabled="!isReady" @click="handleCommit">
          <Sparkles class="h-3.5 w-3.5" />
          <span>{{ t('createSeatCommitAuthoritative') }}</span>
        </DfButton>
      </div>
    </div>
  </div>
</template>
