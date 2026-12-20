<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowUpCircle, CheckCircle2, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { errorMessage } from '@/api/client'
import { rulesetGameplayApi, type JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import BookOfShadowsField, { type BookOfShadowsSpec } from './BookOfShadowsField.vue'
import AdvancementCoreHeader from './AdvancementCoreHeader.vue'
import AdvancementExtraFields from './AdvancementExtraFields.vue'
import {
  ABILITIES,
  buildFeatureChoicesPayload,
  characterLevelOf,
  computeSpellLimit,
  resolveAbilityProfile,
  seedSpellChoices,
  unavailableReasonKey,
  type FeaturePick,
} from './advancementHelpers'

const props = withDefaults(defineProps<{
  open: boolean
  character: JsonRecord
  ruleId?: string
  language?: string
  cardId?: string
  gameKey?: string
  userId?: string
  revision?: number
  targetLevel?: number
}>(), {
  ruleId: '',
  language: '',
  cardId: '',
  gameKey: '',
  userId: '',
  revision: 0,
  targetLevel: 0,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  applied: [character: JsonRecord]
  chainCompleted: [character: JsonRecord]
}>()

const { t, locale } = useAppLocale()
const workingCharacter = ref<JsonRecord>(props.character)
const choices = ref<JsonRecord>({ hp_method: 'fixed' })
const spellbookBaseline = ref(0)
const preview = ref<JsonRecord | null>(null)
const pendingChoices = ref<JsonRecord[]>([])
const pendingSubclass = ref('')
const busy = ref(false)
const pendingBusy = ref(false)
const error = ref('')
const currentRevision = ref(props.revision)

const featureSelections = ref<Record<string, FeaturePick[]>>({})
const featureBindChoice = ref<Record<string, string>>({})
const featureReplacements = ref<Record<string, { drop: JsonRecord | string; add: string }>>({})
const knownForms = ref<string[]>([])
const metamagicPicks = ref<string[]>([])
const metamagicDrop = ref('')
const metamagicAdd = ref('')
const bookCantrips = ref<string[]>([])
const bookRituals = ref<string[]>([])

const requirements = computed<JsonRecord[]>(() => (
  Array.isArray(preview.value?.requirements) ? (preview.value.requirements as JsonRecord[]) : []
))
const diff = computed<JsonRecord>(() => (
  preview.value?.diff && typeof preview.value.diff === 'object' ? (preview.value.diff as JsonRecord) : {}
))
const hpDiff = computed<JsonRecord>(() => (diff.value.hp && typeof diff.value.hp === 'object' ? (diff.value.hp as JsonRecord) : {}))
const abilityDiff = computed<JsonRecord>(() => (diff.value.abilities && typeof diff.value.abilities === 'object' ? (diff.value.abilities as JsonRecord) : {}))
const previewErrors = computed<string[]>(() => (
  Array.isArray(preview.value?.errors) ? (preview.value.errors as unknown[]).map(String) : []
))

const reqById = (id: string) => requirements.value.find(item => item.id === id) || null
const subclassReq = computed(() => reqById('subclass_ref'))
const featReq = computed(() => reqById('epic_boon_ref') || reqById('feat_ref'))
const spellReq = computed(() => reqById('class_spell_choices'))
const knownFormsReq = computed(() => requirements.value.find(item => item.kind === 'known_forms') || null)
const metamagicReq = computed(() => requirements.value.find(item => item.kind === 'metamagic') || null)
const metamagicReplaceReq = computed(() => requirements.value.find(item => item.kind === 'metamagic_replace') || null)
const bookOfShadowsReq = computed<BookOfShadowsSpec | null>(() => {
  const row = requirements.value.find(item => item.kind === 'book_of_shadows' || item.id === 'book_of_shadows')
  if (!row || !row.options) return null
  return row as unknown as BookOfShadowsSpec
})
const featureChoiceReqs = computed(() => requirements.value.filter(item => item.kind === 'feature_choice'))
const abilityProfile = computed(() => resolveAbilityProfile(requirements.value, choices.value))

const pendingSubclassRow = computed(() => pendingChoices.value.find(row => row.id === 'subclass_ref') || null)
const targetLevel = computed(() => Math.max(0, Math.floor(Number(props.targetLevel || 0))))
const chained = computed(() => targetLevel.value >= 2 && characterLevelOf(workingCharacter.value) < targetLevel.value)

function resetChoiceState(character: JsonRecord): void {
  workingCharacter.value = character
  choices.value = { hp_method: choices.value.hp_method === 'rolled' ? 'rolled' : 'fixed' }
  featureSelections.value = {}
  featureBindChoice.value = {}
  featureReplacements.value = {}
  knownForms.value = []
  metamagicPicks.value = []
  metamagicDrop.value = ''
  metamagicAdd.value = ''
  bookCantrips.value = []
  bookRituals.value = []
  const seeded = seedSpellChoices(character)
  if (seeded) {
    spellbookBaseline.value = seeded.spellbookBaseline
    choices.value.class_spell_choices = {
      cantrip_refs: seeded.cantrip_refs,
      prepared_spell_refs: seeded.prepared_spell_refs,
      spellbook_refs: seeded.spellbook_refs,
    }
  } else {
    spellbookBaseline.value = 0
  }
}

async function refresh(): Promise<void> {
  busy.value = true
  error.value = ''
  try {
    const res = props.cardId
      ? await rulesetGameplayApi.previewCardAdvancement(props.cardId, choices.value)
      : props.gameKey && props.userId
        ? await rulesetGameplayApi.previewLiveAdvancement(props.gameKey, props.userId, choices.value)
        : await rulesetGameplayApi.previewRulesetAdvancement(
            props.ruleId,
            workingCharacter.value,
            choices.value,
            props.language || locale.value,
          )
    if (typeof res.revision === 'number') currentRevision.value = res.revision
    preview.value = (res.advancement && typeof res.advancement === 'object' ? res.advancement : res) as JsonRecord
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    busy.value = false
  }
}

async function refreshPending(): Promise<void> {
  if (!props.cardId) return
  try {
    const res = await rulesetGameplayApi.fetchCardPendingChoices(props.cardId)
    pendingChoices.value = Array.isArray(res.missing) ? res.missing : []
    if (typeof res.revision === 'number') currentRevision.value = res.revision
  } catch {
    pendingChoices.value = []
  }
}

async function completePendingSubclass(): Promise<void> {
  if (!props.cardId || !pendingSubclass.value) return
  pendingBusy.value = true
  error.value = ''
  try {
    const opId = globalThis.crypto?.randomUUID?.() || `repair-${Date.now()}`
    const res = await rulesetGameplayApi.completeCardChoices(
      props.cardId,
      { subclass_ref: pendingSubclass.value },
      currentRevision.value,
      opId,
    )
    if (typeof res.revision === 'number') currentRevision.value = res.revision
    pendingSubclass.value = ''
    await refreshPending()
    await refresh()
    if (!chained.value && res.character) emit('applied', res.character)
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    pendingBusy.value = false
  }
}

function setChoice(key: string, value: string): void {
  choices.value[key] = value
  if (key === 'feat_ref' || key === 'epic_boon_ref') choices.value.ability_score_increases = {}
  void refresh()
}

function abilityAllowed(ab: string): boolean {
  const allowed = abilityProfile.value?.allowed
  return allowed === 'any' || !Array.isArray(allowed) || allowed.includes(ab)
}

function setAbility(ab: string, val: number): void {
  const cur = { ...((choices.value.ability_score_increases as Record<string, number>) || {}) }
  if (val > 0) cur[ab] = val
  else delete cur[ab]
  choices.value.ability_score_increases = cur
  void refresh()
}

type SpellListKey = 'cantrip_refs' | 'prepared_spell_refs' | 'spellbook_refs'
function selectedSpells(key: SpellListKey): string[] {
  const sc = choices.value.class_spell_choices as JsonRecord | undefined
  return [...((sc?.[key] as string[]) || [])]
}

function toggleSpell(key: SpellListKey, refId: string): void {
  const list = selectedSpells(key)
  const limit = computeSpellLimit(spellReq.value, key, spellbookBaseline.value)
  const idx = list.indexOf(refId)
  if (idx >= 0) list.splice(idx, 1)
  else if (list.length < limit) list.push(refId)
  const next: JsonRecord = { ...((choices.value.class_spell_choices as JsonRecord) || {}), [key]: list }
  if (key === 'spellbook_refs') {
    next.prepared_spell_refs = selectedSpells('prepared_spell_refs').filter(r => list.includes(r))
  }
  choices.value.class_spell_choices = next
  void refresh()
}

function toggleKnownForm(refId: string): void {
  const limit = Number(knownFormsReq.value?.count || 0)
  const idx = knownForms.value.indexOf(refId)
  if (idx >= 0) knownForms.value.splice(idx, 1)
  else if (knownForms.value.length < limit) knownForms.value.push(refId)
  if (knownForms.value.length) choices.value.known_form_refs = [...knownForms.value]
  else delete choices.value.known_form_refs
  void refresh()
}

function toggleMetamagic(val: string): void {
  const limit = Number(metamagicReq.value?.count || 0)
  const idx = metamagicPicks.value.indexOf(val)
  if (idx >= 0) metamagicPicks.value.splice(idx, 1)
  else if (metamagicPicks.value.length < limit) metamagicPicks.value.push(val)
  if (metamagicPicks.value.length) choices.value.metamagic_option_ids = [...metamagicPicks.value]
  else delete choices.value.metamagic_option_ids
  void refresh()
}

function syncMetamagicReplace(): void {
  if (metamagicDrop.value && metamagicAdd.value) {
    choices.value.metamagic_replace = { drop: metamagicDrop.value, add: metamagicAdd.value }
  } else {
    delete choices.value.metamagic_replace
  }
  void refresh()
}

function featureBindValue(option: JsonRecord): string {
  const key = String(option.value)
  if (featureBindChoice.value[key]) return featureBindChoice.value[key]!
  const opts = (option.bind_options as JsonRecord[] | undefined) || []
  return String(opts.find(row => row.available !== false)?.value || '')
}

function toggleFeatureOption(spec: JsonRecord, option: JsonRecord): void {
  const key = String(spec.id)
  const val = String(option.value)
  const binds = (option.bind_options as JsonRecord[] | undefined) || []
  const objRef = binds.length ? featureBindValue(option) : ''
  const list = [...(featureSelections.value[key] || [])]
  const idx = list.findIndex(p => p.ref === val && (p.object_ref || '') === objRef)
  if (idx >= 0) list.splice(idx, 1)
  else if (list.length < Number(spec.count || 1)) list.push(objRef ? { ref: val, object_ref: objRef } : { ref: val })
  if (list.length) featureSelections.value[key] = list
  else delete featureSelections.value[key]
  const built = buildFeatureChoicesPayload(featureChoiceReqs.value, featureSelections.value)
  if (built.length) choices.value.feature_choices = built
  else delete choices.value.feature_choices
  void refresh()
}

watch([bookCantrips, bookRituals], ([c, r]) => {
  const req = bookOfShadowsReq.value
  if (req && c.length === req.cantrip_count && r.length === req.ritual_count) {
    choices.value.book_of_shadows = { cantrips: [...c], rituals: [...r] }
    void refresh()
  } else if (choices.value.book_of_shadows) {
    delete choices.value.book_of_shadows
    void refresh()
  }
}, { deep: true })

async function apply(): Promise<void> {
  if (!preview.value?.ok || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const opId = globalThis.crypto?.randomUUID?.() || `advance-${Date.now()}`
    const res = props.cardId
      ? await rulesetGameplayApi.applyCardAdvancement(props.cardId, choices.value, currentRevision.value, opId)
      : props.gameKey && props.userId
        ? await rulesetGameplayApi.applyLiveAdvancement(props.gameKey, props.userId, choices.value, currentRevision.value, opId)
        : await rulesetGameplayApi.applyRulesetAdvancement(
            props.ruleId,
            workingCharacter.value,
            choices.value,
            props.language || locale.value,
          )
    if (typeof res.revision === 'number') currentRevision.value = res.revision
    const changed = (res.character || {}) as JsonRecord
    const reached = characterLevelOf(changed)
    if (chained.value && reached > characterLevelOf(workingCharacter.value) && reached < targetLevel.value) {
      resetChoiceState(changed)
      preview.value = null
      await refresh()
      return
    }
    if (chained.value) emit('chainCompleted', changed)
    else emit('applied', changed)
    emit('update:open', false)
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    busy.value = false
  }
}

watch(() => props.open, isOpen => {
  if (isOpen) {
    currentRevision.value = props.revision
    resetChoiceState(props.character)
    preview.value = null
    void refresh()
    void refreshPending()
  }
}, { immediate: true })
</script>

<template>
  <DfModal :open="open" :title="t('advModalTitle')" size="xl" @update:open="emit('update:open', $event)">
    <div class="space-y-4" data-testid="advancement-choice-modal">
      <AdvancementCoreHeader
        :pending-subclass-row="pendingSubclassRow"
        :pending-subclass="pendingSubclass"
        :pending-busy="pendingBusy"
        :error="error"
        :preview="preview"
        :hp-diff="hpDiff"
        :diff="diff"
        :hp-method="String(choices.hp_method || 'fixed')"
        :hp-roll="typeof choices.hp_roll === 'number' ? choices.hp_roll : undefined"
        @update:pending-subclass="pendingSubclass = $event"
        @complete-pending-subclass="completePendingSubclass"
        @update:hp-method="choices.hp_method = $event"
        @update:hp-roll="choices.hp_roll = $event"
        @refresh="refresh"
      />

      <template v-if="preview">

        <!-- Subclass -->
        <fieldset v-if="subclassReq" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2 text-xs">
          <legend class="px-1.5 font-semibold text-[var(--text-primary)]">{{ t('advChooseSubclass') }}</legend>
          <select
            :value="choices.subclass_ref || ''"
            class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs"
            @change="setChoice('subclass_ref', ($event.target as HTMLSelectElement).value)"
          >
            <option value="" disabled>{{ t('advChoosePlaceholder') }}</option>
            <option v-for="opt in (subclassReq.options as JsonRecord[])" :key="String(opt.value)" :value="String(opt.value)">
              {{ opt.name }}
            </option>
          </select>
        </fieldset>

        <!-- Feat / Epic Boon -->
        <fieldset v-if="featReq" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2 text-xs">
          <legend class="px-1.5 font-semibold text-[var(--text-primary)]">{{ t('advChooseFeat') }}</legend>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
            <label
              v-for="opt in (featReq.options as JsonRecord[])"
              :key="String(opt.value)"
              class="flex items-start gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2 cursor-pointer"
              :class="{ 'opacity-50': opt.available === false }"
            >
              <input
                type="radio"
                :name="String(featReq.id)"
                :disabled="opt.available === false"
                :checked="choices[String(featReq.id)] === opt.value"
                @change="setChoice(String(featReq.id), String(opt.value))"
              >
              <span class="min-w-0">
                <strong class="block text-[var(--text-primary)]">{{ opt.name }}</strong>
                <small v-if="opt.available === false" class="text-[var(--danger)]">{{ t(unavailableReasonKey(opt.unavailable_reasons)) }}</small>
              </span>
            </label>
          </div>
        </fieldset>

        <!-- Ability Score Increase -->
        <fieldset v-if="abilityProfile" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-2 text-xs">
          <legend class="px-1.5 font-semibold text-[var(--text-primary)]">
            {{ t('advAsiTitle', { total: abilityProfile.total }) }}
          </legend>
          <p v-if="abilityProfile.auto" class="text-[var(--accent-strong)] font-mono">
            {{ abilityProfile.auto.ability.toUpperCase() }} +{{ abilityProfile.auto.points }}
          </p>
          <div v-else class="grid grid-cols-3 sm:grid-cols-6 gap-2">
            <label v-for="ab in ABILITIES" :key="ab" class="space-y-1 text-center" :class="{ 'opacity-45': !abilityAllowed(ab) }">
              <span class="block font-mono uppercase text-[var(--text-muted)]">{{ ab }} ({{ abilityDiff[ab] ?? '' }})</span>
              <select
                :disabled="!abilityAllowed(ab)"
                :value="((choices.ability_score_increases as JsonRecord)?.[ab]) || 0"
                class="w-full h-8 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-1 font-mono text-xs"
                @change="setAbility(ab, Number(($event.target as HTMLSelectElement).value))"
              >
                <option :value="0">+0</option>
                <option :value="1">+1</option>
                <option v-if="abilityProfile.pattern === '2_or_1_1'" :value="2">+2</option>
              </select>
            </label>
          </div>
        </fieldset>

        <!-- Extra Choices (Wild Shape / Metamagic / Feature Choices / Class Spells) -->
        <AdvancementExtraFields
          :known-forms-req="knownFormsReq"
          :known-forms="knownForms"
          :metamagic-req="metamagicReq"
          :metamagic-picks="metamagicPicks"
          :metamagic-replace-req="metamagicReplaceReq"
          :metamagic-drop="metamagicDrop"
          :metamagic-add="metamagicAdd"
          :feature-choice-reqs="featureChoiceReqs"
          :feature-selections="featureSelections"
          :feature-bind-choice="featureBindChoice"
          :spell-req="spellReq"
          :spellbook-baseline="spellbookBaseline"
          :selected-spells="selectedSpells"
          @toggle-known-form="toggleKnownForm"
          @toggle-metamagic="toggleMetamagic"
          @update:metamagic-drop="metamagicDrop = $event"
          @update:metamagic-add="metamagicAdd = $event"
          @sync-metamagic-replace="syncMetamagicReplace"
          @toggle-feature-option="toggleFeatureOption"
          @set-feature-bind="(optVal, bindVal) => { featureBindChoice[optVal] = bindVal }"
          @toggle-spell="toggleSpell"
        />

        <!-- Book of Shadows (#1162) -->
        <BookOfShadowsField
          v-if="bookOfShadowsReq"
          v-model:cantrips="bookCantrips"
          v-model:rituals="bookRituals"
          :field="bookOfShadowsReq"
        />

        <!-- Validation Errors -->
        <div v-if="previewErrors.length" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)] space-y-0.5">
          <p v-for="(err, idx) in previewErrors" :key="idx">{{ err }}</p>
        </div>
      </template>

      <!-- Footer -->
      <div class="flex items-center justify-between gap-2 pt-3 border-t border-[var(--border-subtle)]">
        <DfButton size="xs" variant="outline" :loading="busy" @click="refresh">
          <Sparkles class="h-3.5 w-3.5" />
          <span>{{ t('rulesetAdvPreview') }}</span>
        </DfButton>
        <div class="flex gap-2">
          <DfButton size="xs" variant="ghost" @click="emit('update:open', false)">{{ t('cancel') }}</DfButton>
          <DfButton size="xs" variant="primary" :disabled="!preview?.ok || busy" :loading="busy" data-testid="adv-apply-btn" @click="apply">
            <CheckCircle2 v-if="preview?.ok" class="h-3.5 w-3.5" />
            <ArrowUpCircle v-else class="h-3.5 w-3.5" />
            <span>{{ t('rulesetAdvApply') }}</span>
          </DfButton>
        </div>
      </div>
    </div>
  </DfModal>
</template>

<style scoped>
</style>
