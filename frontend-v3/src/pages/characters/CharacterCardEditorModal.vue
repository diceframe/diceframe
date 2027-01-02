<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertTriangle, Dices, ImagePlus, Plus, Trash2, User } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import CharacterItemsEditor from './CharacterItemsEditor.vue'
import CardAuthoritativeSummaryBar from './CardAuthoritativeSummaryBar.vue'
import PortraitPickerModal from './PortraitPickerModal.vue'
import RoleplayProfileEditor, { type RoleplayProfile } from '@/components/common/RoleplayProfileEditor.vue'
import VoicePicker from '@/components/common/VoicePicker.vue'
import StandingPortraitField from '@/features/portraits/StandingPortraitField.vue'
import type { StandingPortraitExpressions, StandingPortraitRef } from '@/api/modules/standingPortraits'
import GenericCharacterBuilder from '@/features/rulesets/GenericCharacterBuilder.vue'
import { resolveRulesetBuilderForRule } from '@/features/rulesets/uiRegistry'
import AdvancementWorkbenchHost from '@/features/rulesets/workbench/components/AdvancementWorkbenchHost.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import {
  buildCardPayload,
  extractCardEditorFields,
  rollLocalAbilitiesForSchema,
  suggestAttributesFromSchema,
  validateCharacterSchemaBudget,
  type EquipmentRow,
  type InventoryRow,
  type RuleAttrSpec,
} from './characterSchemaHelper'
import { charactersApi } from '@/api/endpoints'
import { discoverRuleBuilder, finalizeAuthoritativeCharacter, type RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { errorMessage } from '@/api/client'
import type { CharacterCard, CharacterPortrait, RuleSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { resolveRuleTitle } from '@/lib/ruleDisplay'
import { stableRowKey } from '@/lib/stableKey'
import { useToastStore } from '@/stores/useToastStore'
import StartingLevelAdvanceHost from './StartingLevelAdvanceHost.vue'
import PersonaProfileEditor from './PersonaProfileEditor.vue'
import { blankPersonaProfile, mergePersonaProfileIntoFinalized, personaProfileOf, personaProfilePayload, type PersonaProfileFields } from './personaProfile'
import { useCardEditorDraftGuard } from './useCardEditorDraftGuard'
const props = defineProps<{
  card: CharacterCard | null
  rules: RuleSummary[]
}>()
const emit = defineEmits<{
  close: []
  saved: []
}>()
const { locale, t } = useAppLocale()
const toast = useToastStore()
const draft = ref<CharacterCard | null>(null)
const editStep = ref<1 | 2 | 3 | 4>(1)
const useGenericBuilder = ref(false)
const useAuthoritativeBuilder = ref(false)
const saving = ref(false); const rollingAbilities = ref(false)
const rolledScores = ref<number[]>([])
const customAttrs = ref<Array<{ key: string; value: number }>>([])
const customSkills = ref<Array<{ name: string; value: number }>>([])
const customGold = ref(0)
const equipmentRows = ref<EquipmentRow[]>([])
const inventoryRows = ref<InventoryRow[]>([])
const editingPortrait = ref<CharacterPortrait | null>(null)
const standingPortrait = ref<StandingPortraitRef | null>(null)
const standingPortraitExpressions = ref<StandingPortraitExpressions>({})
const standingPortraitDirty = ref(false)
const voiceProfile = ref(''); const roleplayProfile = ref<RoleplayProfile | null>(null)
const portraitPickerOpen = ref(false); const cardAdvOpen = ref(false)
const startLevelAdv = ref<InstanceType<typeof StartingLevelAdvanceHost> | null>(null)
const personaProfile = ref<PersonaProfileFields>(blankPersonaProfile())
const builderDiscovery = ref<RuleBuilderDiscovery>({ supported: false, quickPresets: [], genericChoices: null })
const selectedPresetId = ref(''); const ruleAttrs = ref<RuleAttrSpec[]>([])
const ruleAttrsTotal = ref<number | null>(null); const ruleMeta = ref<Record<string, unknown>>({})
const editorSnapshot = () => JSON.stringify([draft.value?.rule_id, draft.value?.character_name, draft.value?.race, draft.value?.class, draft.value?.background, customAttrs.value, customSkills.value, customGold.value, equipmentRows.value, inventoryRows.value, editingPortrait.value, standingPortrait.value, standingPortraitExpressions.value, voiceProfile.value, roleplayProfile.value, personaProfile.value, selectedPresetId.value])
const draftGuard = useCardEditorDraftGuard({ snapshot: editorSnapshot, active: computed(() => Boolean(draft.value)) })
async function requestClose() { if (!saving.value && (await draftGuard.confirmClose())) emit('close') }
function cardId(c: CharacterCard | null): string {
  return String(c?.card_id || c?.id || '')
}
const isEditingExisting = computed(() => Boolean(cardId(draft.value)))
const editingIsAuthoritative = computed(() =>
  Boolean(draft.value && isEditingExisting.value && (draft.value as unknown as Record<string, unknown>).ruleset_character),
)
const canUseGenericBuilder = computed(() =>
  Boolean(!isEditingExisting.value && builderDiscovery.value.genericChoices && draft.value?.rule_id),
)
const authoritativeBuilder = computed(() => resolveRulesetBuilderForRule(String(draft.value?.rule_id || ''), props.rules))
const canUseAuthoritativeBuilder = computed(() =>
  Boolean(authoritativeBuilder.value && !isEditingExisting.value && builderDiscovery.value.supported && !builderDiscovery.value.genericChoices && draft.value?.rule_id),
)
const budgetStatus = computed(() =>
  validateCharacterSchemaBudget({
    attrs: customAttrs.value,
    ruleAttrs: ruleAttrs.value,
    attrTotal: ruleAttrsTotal.value,
    skills: customSkills.value,
    maxSkills: Number(ruleMeta.value.max_skills || 0),
    maxSkillValue: Number(ruleMeta.value.max_skill_value || 0),
    skillPointsBudget: Number(ruleMeta.value.skill_points || ruleMeta.value.skill_point_budget || 0) || null,
  }),
)
let ruleLoadSeq = 0
async function loadRuleSchemaAndBuilder(ruleId: string, isNew: boolean) {
  if (!ruleId) return
  const loadSeq = ++ruleLoadSeq
  const loadLocale = locale.value
  const isCurrent = () => loadSeq === ruleLoadSeq && String(draft.value?.rule_id || ruleId) === ruleId && locale.value === loadLocale
  try {
    const schema = await charactersApi.characterSchema(ruleId, loadLocale)
    if (!isCurrent()) return
    ruleAttrs.value = Array.isArray(schema.rule_attrs) ? schema.rule_attrs : []; ruleAttrsTotal.value = schema.rule_attrs_total != null ? Number(schema.rule_attrs_total) : null
    ruleMeta.value = (schema.rule_meta && typeof schema.rule_meta === 'object' ? schema.rule_meta : {}) as Record<string, unknown>
    const beforeSchemaDefaults = editorSnapshot()
    if (isNew && ruleAttrs.value.length && !customAttrs.value.length) {
      customAttrs.value = suggestAttributesFromSchema(ruleAttrs.value, ruleAttrsTotal.value)
    }
    draftGuard.syncBaselineIfPristine(beforeSchemaDefaults)
  } catch {
    if (!isCurrent()) return
    ruleAttrs.value = []; ruleAttrsTotal.value = null; ruleMeta.value = {}
  }
  if (!isCurrent()) return
  if (isNew) {
    const beforeBuilderDefaults = editorSnapshot(); const presetBeforeDiscovery = selectedPresetId.value
    const discovery = await discoverRuleBuilder(ruleId, loadLocale)
    if (!isCurrent()) return
    builderDiscovery.value = discovery
    const editedDuringDiscovery = editorSnapshot() !== beforeBuilderDefaults
    if (selectedPresetId.value === presetBeforeDiscovery) selectedPresetId.value = builderDiscovery.value.quickPresets[0]?.id || ''
    useGenericBuilder.value = Boolean(builderDiscovery.value.genericChoices && !builderDiscovery.value.quickPresets.length)
    useAuthoritativeBuilder.value = Boolean(builderDiscovery.value.supported && !builderDiscovery.value.genericChoices)
    if (!editedDuringDiscovery) draftGuard.syncBaselineIfPristine(beforeBuilderDefaults)
  } else {
    builderDiscovery.value = { supported: false, quickPresets: [], genericChoices: null }; useGenericBuilder.value = false; useAuthoritativeBuilder.value = false
  }
}
watch(
  () => props.card,
  (c) => {
    if (!c) {
      draft.value = null
      return
    }
    editStep.value = 1
    rolledScores.value = []
    cardAdvOpen.value = false
    const existing = Boolean(cardId(c))
    const parsed = extractCardEditorFields(c)
    customAttrs.value = parsed.attrs
    customSkills.value = parsed.skills
    customGold.value = parsed.gold
    equipmentRows.value = parsed.equipment
    inventoryRows.value = parsed.inventory
    editingPortrait.value = (parsed.portrait || null) as CharacterPortrait | null
    standingPortrait.value = parsed.standing_portrait?.kind === 'upload' && parsed.standing_portrait.asset_id ? { ...parsed.standing_portrait } : null
    standingPortraitExpressions.value = { ...(parsed.standing_portrait_expressions || {}) }
    standingPortraitDirty.value = false
    voiceProfile.value = parsed.voice_profile; roleplayProfile.value = parsed.roleplay_profile as RoleplayProfile | null
    personaProfile.value = personaProfileOf(c); draft.value = { ...c }; draftGuard.captureBaseline()
    const rid = String(c.rule_id || props.rules[0]?.rule_id || '')
    if (rid) void loadRuleSchemaAndBuilder(rid, !existing)
  },
  { immediate: true },
)
watch(
  () => draft.value?.rule_id,
  (rid, prev) => {
    if (rid && rid !== prev && draft.value && !isEditingExisting.value) {
      customAttrs.value = []
      void loadRuleSchemaAndBuilder(String(rid), true)
    }
  },
)
async function rollAbilitiesForRule() {
  if (!draft.value) return
  const ruleId = draft.value.rule_id || props.rules[0]?.rule_id || ''
  if (!ruleId) return
  rollingAbilities.value = true
  try {
    let vals: number[] = []
    if (builderDiscovery.value.supported && !builderDiscovery.value.genericChoices) {
      const res = await charactersApi.builderRollAbilities(ruleId)
      vals = Array.isArray(res.values) ? res.values.map(Number) : []
    } else {
      const specs = ruleAttrs.value.length ? ruleAttrs.value : customAttrs.value.map(a => ({ key: a.key, min: 3, max: 18 }))
      vals = rollLocalAbilitiesForSchema(specs, ruleAttrsTotal.value)
    }
    rolledScores.value = vals
    if (vals.length && !customAttrs.value.length) {
      const keys = ruleAttrs.value.map(a => a.key)
      customAttrs.value = vals.map((v, i) => ({ key: keys[i] || `STAT_${i + 1}`, value: v }))
    } else if (vals.length) {
      customAttrs.value = customAttrs.value.map((a, i) => ({ key: a.key, value: vals[i] ?? a.value }))
    }
  } catch (err) { toast.error(errorMessage(err)) } finally { rollingAbilities.value = false }
}
function onCardAdvApplied() {
  toast.success(t('applyLevelUp'))
  cardAdvOpen.value = false
  emit('saved')
  emit('close')
}
function notifyCardCreated() {
  toast.success(t('characterSaved'))
  emit('saved')
  emit('close')
}
async function handleGenericBuilderSubmit(character: Record<string, unknown>, options?: { targetLevel?: number }) {
  saving.value = true
  try {
    if (await startLevelAdv.value?.start(character, options?.targetLevel)) return
    notifyCardCreated()
  } catch (err) { toast.error(errorMessage(err)) } finally { saving.value = false }
}
async function saveCard() {
  if (!draft.value || !draft.value.character_name.trim()) return
  if (!editingIsAuthoritative.value && !budgetStatus.value.valid) {
    toast.error(t('schemaBudgetExceeded'))
    return
  }
  saving.value = true
  try {
    const id = cardId(draft.value)
    const hasStanding = standingPortraitDirty.value || Boolean(standingPortrait.value) || Object.keys(standingPortraitExpressions.value || {}).length > 0
    const standingFields = hasStanding ? { standing_portrait: standingPortrait.value, standing_portrait_expressions: Object.keys(standingPortraitExpressions.value || {}).length ? standingPortraitExpressions.value : null } : {}
    const basePayload = buildCardPayload({
      character_name: draft.value.character_name, race: draft.value.race, class: draft.value.class, background: draft.value.background,
      gold: customGold.value, portrait: editingPortrait.value, voice_profile: voiceProfile.value, roleplay_profile: roleplayProfile.value,
      ...standingFields,
      profile: personaProfilePayload(personaProfile.value, { includeBackstory: false }),
      attrs: customAttrs.value, skills: customSkills.value, equipment: equipmentRows.value, inventory: inventoryRows.value,
    })
    if (id) {
      if (editingIsAuthoritative.value) {
        await charactersApi.updateCardProfile(id, { character_name: draft.value.character_name.trim(), portrait: editingPortrait.value, roleplay_profile: roleplayProfile.value, ...standingFields, profile: personaProfilePayload(personaProfile.value) })
      } else {
        await charactersApi.updateCard(id, basePayload)
      }
    } else {
      const targetRuleId = draft.value.rule_id || props.rules[0]?.rule_id || ''
      let createPayload: Record<string, unknown> = { ...basePayload, rule_id: targetRuleId }
      const disc = await discoverRuleBuilder(targetRuleId, locale.value)
      if (disc.supported) {
        const finalized = await finalizeAuthoritativeCharacter(targetRuleId, disc, { presetId: selectedPresetId.value || undefined, name: draft.value.character_name.trim(), background: draft.value.background || '', portrait: editingPortrait.value, language: locale.value })
        if (finalized) {
          const finalizedWithProfile = mergePersonaProfileIntoFinalized(finalized, personaProfile.value)
          createPayload = { ...finalizedWithProfile, rule_id: targetRuleId, character_name: draft.value.character_name.trim(), ...standingFields, ...(voiceProfile.value ? { voice_profile: voiceProfile.value } : {}), ...(roleplayProfile.value ? { roleplay_profile: roleplayProfile.value } : {}), ...(editingPortrait.value ? { portrait: editingPortrait.value } : {}) }
        }
      }
      await charactersApi.createCard(createPayload)
    }
    draftGuard.captureBaseline()
    toast.success(t('characterSaved'))
    emit('saved')
    emit('close')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}
function attrSpecFor(key: string): RuleAttrSpec | undefined {
  return ruleAttrs.value.find(a => a.key === key)
}
</script>

<template>
  <DfModal
    :open="Boolean(draft)"
    :title="isEditingExisting ? t('editCharacterCard') : t('newCharacterCard')"
    :width="canUseAuthoritativeBuilder && useAuthoritativeBuilder ? 'max-w-5xl' : 'max-w-2xl'"
    @close="requestClose"
  >
    <div v-if="draft" class="space-y-4">
      <!-- Rule selector & Generic Builder switch when creating -->
      <div v-if="!isEditingExisting" class="flex flex-wrap items-end gap-2.5">
        <div class="flex-1 min-w-[200px] space-y-1">
          <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('ruleSystem') }}</label>
          <select v-model="draft.rule_id" class="h-[34px] w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-[13px] text-[var(--text-primary)]">
            <option v-for="r in rules" :key="r.rule_id" :value="r.rule_id">{{ resolveRuleTitle(r as unknown as Record<string, unknown>, locale, r.rule_id) }}</option>
          </select>
        </div>
        <div v-if="canUseAuthoritativeBuilder" class="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-0.5 text-[11px]">
          <button type="button" class="h-7 px-2.5 rounded-md cursor-pointer" :class="useAuthoritativeBuilder ? 'bg-[var(--bg-surface-1)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="useAuthoritativeBuilder = true">
            {{ t('createSeatRuleBuilder') }}
          </button>
          <button type="button" class="h-7 px-2.5 rounded-md cursor-pointer" :class="!useAuthoritativeBuilder ? 'bg-[var(--bg-surface-1)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="useAuthoritativeBuilder = false">
            {{ t('standardWizardMode') }}
          </button>
        </div>
        <div v-else-if="canUseGenericBuilder" class="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-0.5 text-[11px]">
          <button type="button" class="h-7 px-2.5 rounded-md cursor-pointer" :class="useGenericBuilder ? 'bg-[var(--bg-surface-1)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="useGenericBuilder = true">
            {{ t('genericBuilderMode') }}
          </button>
          <button type="button" class="h-7 px-2.5 rounded-md cursor-pointer" :class="!useGenericBuilder ? 'bg-[var(--bg-surface-1)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="useGenericBuilder = false">
            {{ t('standardWizardMode') }}
          </button>
        </div>
      </div>

      <!-- Authoritative Ruleset Character Builder (e.g. 5e 2024) -->
      <component
        :is="authoritativeBuilder"
        v-if="canUseAuthoritativeBuilder && useAuthoritativeBuilder && draft.rule_id"
        :key="`${draft.rule_id}:${locale}`"
        :rule-id="draft.rule_id"
        :language="locale"
        :initial-name="draft.character_name"
        :initial-background="draft.background"
        :initial-portrait="editingPortrait"
        show-target-level
        @submit="handleGenericBuilderSubmit"
        @cancel="requestClose"
      />

      <!-- Ruleset-Driven Generic Character Builder -->
      <GenericCharacterBuilder
        v-else-if="canUseGenericBuilder && useGenericBuilder && draft.rule_id"
        :key="`${draft.rule_id}:${locale}`"
        :rule-id="draft.rule_id"
        :language="locale"
        @submit="handleGenericBuilderSubmit"
        @cancel="requestClose"
      />

      <template v-else>
        <!-- Authoritative Card Summary & Advancement -->
        <CardAuthoritativeSummaryBar v-if="editingIsAuthoritative && draft" :card="draft" @level-up="cardAdvOpen = true" />

        <div v-if="!editingIsAuthoritative" class="grid grid-cols-4 gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 text-[11px]">
          <button v-for="n in ([1, 2, 3, 4] as const)" :key="n" type="button" class="h-7 rounded-lg font-medium cursor-pointer" :class="editStep === n ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="editStep = n">
            {{ n === 1 ? t('character') : n === 2 ? t('cardStatsLabel') : n === 3 ? t('skills') : t('inventory') }}
          </button>
        </div>

        <!-- Step 1: Identity, Portrait, Voice, Roleplay -->
        <template v-if="editStep === 1">
          <div class="flex items-center gap-3">
            <div class="h-14 w-14 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] overflow-hidden grid place-items-center shrink-0">
              <img v-if="editingPortrait?.url" :src="editingPortrait.url" :alt="draft.character_name" class="h-full w-full object-cover" />
              <User v-else class="h-6 w-6 text-[var(--text-muted)]" />
            </div>
            <DfButton size="xs" variant="outline" @click="portraitPickerOpen = true">
              <ImagePlus class="h-3.5 w-3.5" /><span>{{ t('portraitPicker') }}</span>
            </DfButton>
          </div>
          <div class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('characterName') }}</label>
            <DfInput v-model="draft.character_name" />
          </div>
          <div v-if="!isEditingExisting && builderDiscovery.quickPresets.length" class="space-y-1.5 rounded-xl border border-[var(--accent-border)]/40 bg-[var(--accent-soft)]/35 p-3">
            <label class="text-[11px] font-semibold text-[var(--accent-strong)]">{{ t('chooseTemplate') }}</label>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
              <button
                v-for="preset in builderDiscovery.quickPresets"
                :key="preset.id"
                type="button"
                class="rounded-lg border px-2.5 py-2 text-left transition-colors cursor-pointer"
                :class="selectedPresetId === preset.id ? 'border-[var(--accent-border)] bg-[var(--bg-surface-1)] text-[var(--text-primary)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 text-[var(--text-secondary)]'"
                @click="selectedPresetId = preset.id"
              >
                <div class="text-xs font-semibold truncate">{{ preset.name }}</div>
                <div v-if="preset.summary" class="text-[10.5px] text-[var(--text-muted)] line-clamp-1 mt-0.5">{{ preset.summary }}</div>
              </button>
            </div>
          </div>
          <div class="grid grid-cols-2 gap-3">
            <div class="space-y-1"><label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('originIdentity') }}</label><DfInput v-model="draft.race" /></div>
            <div class="space-y-1"><label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('classRole') }}</label><DfInput v-model="draft.class" /></div>
          </div>
          <div v-if="!editingIsAuthoritative" class="space-y-1">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('background') }}</label>
            <textarea data-testid="card-editor-background" v-model="draft.background" rows="3" class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 text-[13px] text-[var(--text-primary)] outline-none" />
          </div>
          <PersonaProfileEditor v-model="personaProfile" :hide-backstory="!editingIsAuthoritative" />
          <StandingPortraitField
            v-model:standing-portrait="standingPortrait"
            v-model:standing-portrait-expressions="standingPortraitExpressions"
            v-model:voice-profile="voiceProfile"
            :character-name="draft.character_name"
            :language="locale"
            @updated="standingPortraitDirty = true"
          />
          <VoicePicker v-if="!editingIsAuthoritative" v-model="voiceProfile" :language="locale" compact />
          <RoleplayProfileEditor v-model="roleplayProfile" compact />
        </template>

        <!-- Step 2: Attributes + Schema Budget Validation -->
        <template v-else-if="editStep === 2">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2 text-xs">
              <span class="font-semibold text-[var(--text-secondary)]">{{ t('builderRollAbilities') }}</span>
              <span
                v-if="budgetStatus.attrTotal"
                class="px-2 py-0.5 rounded-full font-mono text-[11px]"
                :class="budgetStatus.attrOverBudget ? 'bg-[var(--danger-soft)] text-[var(--danger)] font-bold' : 'bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
              >
                {{ budgetStatus.attrSum }} / {{ budgetStatus.attrTotal }}
              </span>
            </div>
            <div class="flex gap-1.5">
              <DfButton size="xs" variant="outline" :title="t('add')" :aria-label="t('add')" @click="customAttrs.push({ key: `STAT_${customAttrs.length + 1}`, value: 10 })"><Plus class="h-3 w-3" /></DfButton>
              <DfButton size="xs" variant="accent-soft" :loading="rollingAbilities" @click="rollAbilitiesForRule"><Dices class="h-3.5 w-3.5" /><span>{{ t('rollAction') }}</span></DfButton>
            </div>
          </div>
          <div v-if="budgetStatus.attrOverBudget || budgetStatus.outOfRangeKeys.length" class="rounded-lg border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-2.5 text-xs text-[var(--danger)] flex items-center gap-2">
            <AlertTriangle class="h-4 w-4 shrink-0" />
            <span>{{ t('schemaBudgetExceeded') }}</span>
          </div>
          <div v-if="rolledScores.length" class="flex flex-wrap gap-1.5">
            <span v-for="(v, i) in rolledScores" :key="`${i}-${v}`" class="px-2 py-0.5 rounded-md bg-[var(--accent-soft)] border border-[var(--accent-border)] text-xs font-mono font-bold text-[var(--accent-strong)]">{{ v }}</span>
          </div>
          <div class="grid grid-cols-2 sm:grid-cols-3 gap-2">
            <div v-for="row in customAttrs" :key="stableRowKey(row, 'attr')" class="space-y-0.5 rounded-lg border p-2" :class="budgetStatus.outOfRangeKeys.includes(row.key) ? 'border-[var(--danger)] bg-[var(--danger-soft)]/30' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'">
              <div class="flex items-center justify-between gap-1">
                <input v-model="row.key" class="w-full bg-transparent text-[10.5px] font-semibold uppercase text-[var(--text-muted)] outline-none" />
                <span v-if="attrSpecFor(row.key)?.min !== undefined || attrSpecFor(row.key)?.max !== undefined" class="text-[10px] font-mono text-[var(--text-muted)] shrink-0">
                  {{ attrSpecFor(row.key)?.min ?? '' }}–{{ attrSpecFor(row.key)?.max ?? '' }}
                </span>
              </div>
              <input v-model.number="row.value" type="number" :min="attrSpecFor(row.key)?.min" :max="attrSpecFor(row.key)?.max" class="h-8 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs font-mono text-[var(--text-primary)] outline-none" />
            </div>
          </div>
        </template>

        <!-- Step 3: Skills & Currency -->
        <template v-else-if="editStep === 3">
          <div class="flex items-center justify-between">
            <div class="flex items-center gap-2">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('skills') }}</label>
              <span v-if="budgetStatus.maxSkills" class="text-[11px] font-mono" :class="budgetStatus.skillOverCount ? 'text-[var(--danger)] font-bold' : 'text-[var(--text-muted)]'">
                {{ budgetStatus.skillCount }}/{{ budgetStatus.maxSkills }}
              </span>
              <span v-if="budgetStatus.skillPointsBudget" class="text-[11px] font-mono" :class="budgetStatus.skillOverBudget ? 'text-[var(--danger)] font-bold' : 'text-[var(--text-muted)]'">
                {{ budgetStatus.skillPointsSpent }}/{{ budgetStatus.skillPointsBudget }}
              </span>
            </div>
            <DfButton size="xs" variant="outline" :title="t('addSkill')" :aria-label="t('addSkill')" @click="customSkills.push({ name: '', value: 0 })"><Plus class="h-3 w-3" /></DfButton>
          </div>
          <div class="space-y-2 max-h-48 overflow-y-auto">
            <div v-for="(sk, i) in customSkills" :key="stableRowKey(sk, 'skill')" class="flex items-center gap-2">
              <DfInput v-model="sk.name" :placeholder="t('cardSkillPlaceholder')" class="flex-1" />
              <input v-model.number="sk.value" type="number" class="h-9 w-20 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs font-mono" />
              <button type="button" class="text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="customSkills.splice(i, 1)" :aria-label="t('deleteSkill')"><Trash2 class="h-3.5 w-3.5" /></button>
            </div>
          </div>
          <div class="space-y-1 pt-2 border-t border-[var(--border-subtle)]">
            <label class="text-xs font-medium text-[var(--text-secondary)]">{{ t('cardCurrencyLabel') }}</label>
            <input v-model.number="customGold" type="number" class="h-9 w-40 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs font-mono" />
          </div>
        </template>

        <!-- Step 4: Structured Equipment & Inventory -->
        <CharacterItemsEditor
          v-else
          v-model:equipment="equipmentRows"
          v-model:inventory="inventoryRows"
        />
      </template>
    </div>

    <template v-if="!(canUseGenericBuilder && useGenericBuilder) && !(canUseAuthoritativeBuilder && useAuthoritativeBuilder)" #footer>
      <DfButton variant="ghost" @click="requestClose">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="saving" :disabled="!editingIsAuthoritative && !budgetStatus.valid" @click="saveCard">
        {{ t('saveAction') }}
      </DfButton>
    </template>

    <PortraitPickerModal
      :open="portraitPickerOpen"
      :character-name="draft?.character_name"
      @close="portraitPickerOpen = false"
      @select="(p) => { editingPortrait = p }"
    />

    <AdvancementWorkbenchHost
      v-if="draft && cardId(draft)"
      v-model:open="cardAdvOpen"
      :card-id="cardId(draft)"
      :character="(draft as unknown as JsonRecord)"
      :rule-id="String(draft.rule_id || '')"
      :language="locale"
      @applied="onCardAdvApplied"
    />

    <StartingLevelAdvanceHost ref="startLevelAdv" :language="locale" :rule-id="String(draft?.rule_id || '')" @created="notifyCardCreated" />
  </DfModal>
</template>
