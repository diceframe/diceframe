<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { BookmarkPlus, Dices, ShieldCheck, SlidersHorizontal, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import CharacterSheetForm, { type CharacterFormDraft, type RuleAttrSpec } from '@/components/character/CharacterSheetForm.vue'
import GenericCharacterBuilder from '@/features/rulesets/GenericCharacterBuilder.vue'
import { resolveRulesetUi } from '@/features/rulesets/uiRegistry'
import { characterBackstoryOf, withRulesetBackstory, type RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { canonicalHasCompatibleRule } from '@/features/create/createDraftStorage'
import { rollLocalAbilitiesForSchema, suggestAttributesFromSchema } from '@/pages/characters/characterSchemaHelper'
import type { PartyDraft } from './CreatePartyStep.vue'
import { charactersApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { CharacterPortrait } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { localizeAttrKey } from '@/lib/ruleDisplay'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  open: boolean
  seat: PartyDraft | null
  seatIndex: number
  activeRuleId: string
  gameLanguage: string
  ruleBuilder: RuleBuilderDiscovery
  /** Server-declared ruleset runtime id (`ruleset_runtime.id`) of the active rule. */
  rulesetId?: string
  initialTab?: 'sheet' | 'builder'
}>()

const emit = defineEmits<{
  close: []
  save: [patch: Partial<PartyDraft>]
  'card-saved': [cardId: string]
}>()

const { locale, t } = useAppLocale()
const toast = useToastStore()

const editorTab = ref<'sheet' | 'builder'>('sheet')
const ruleAttrs = ref<RuleAttrSpec[]>([])
const ruleAttrBudget = ref<number | undefined>(undefined)
const ruleClasses = ref<string[]>([])
const ruleSkillPools = ref<Record<string, string[]>>({})
const ruleSkillBaseLookup = ref<Record<string, { base?: number; formula?: string }>>({})
const ruleOriginPath = ref<Record<string, unknown>>({})
const ruleClassStarterItems = ref<Record<string, { equipment?: Array<Record<string, unknown>>; inventory?: Array<Record<string, unknown>> }>>({})
const ruleStartingSkillsBook = ref<Record<string, string>>({})
const savingToLibrary = ref(false)
const syncLibraryAfterSave = ref(false)

const formDraft = ref<CharacterFormDraft>({
  character_name: '',
  race: '',
  class: '',
  level: 1,
  hp: '',
  max_hp: '',
  background: '',
  portrait: null,
  attributes: {},
  skills: [],
})

const authoritativeBuilder = computed(() =>
  resolveRulesetUi(props.rulesetId, props.activeRuleId)?.authoritativeBuilder || null,
)
const hasGenericBuilder = computed(() => Boolean(props.activeRuleId && props.ruleBuilder.genericChoices))
const hasAuthoritativeBuilder = computed(() => Boolean(authoritativeBuilder.value && props.activeRuleId && props.ruleBuilder.supported && !hasGenericBuilder.value))
const hasAnyBuilder = computed(() => hasGenericBuilder.value || hasAuthoritativeBuilder.value)
const seatHasAuth = computed(() => canonicalHasCompatibleRule(props.seat?.ruleset_character, props.activeRuleId))

const authSummary = computed(() => {
  if (!seatHasAuth.value || !props.seat?.ruleset_character) return null
  const rc = props.seat.ruleset_character
  const res = (rc.resources && typeof rc.resources === 'object' ? rc.resources : {}) as Record<string, unknown>
  const derived = (rc.derived && typeof rc.derived === 'object' ? rc.derived : {}) as Record<string, unknown>
  const build = (rc.build && typeof rc.build === 'object' ? rc.build : {}) as Record<string, unknown>
  const abilities = (rc.abilities && typeof rc.abilities === 'object' ? rc.abilities : rc.attributes || {}) as Record<string, unknown>
  return {
    level: Number(build.level ?? rc.level ?? props.seat.level ?? 1),
    hp: res.hp ?? derived.hp,
    maxHp: derived.max_hp ?? res.max_hp,
    ac: derived.armor_class ?? derived.ac ?? res.armor_class ?? res.ac,
    attrs: Object.entries(abilities)
      .map(([k, v]) => ({ key: localizeAttrKey(k, t), val: Number(v) }))
      .filter(x => Number.isFinite(x.val)),
  }
})

async function loadRuleSchema() {
  if (!props.activeRuleId) {
    ruleAttrs.value = []
    ruleAttrBudget.value = undefined
    ruleClasses.value = []
    ruleSkillPools.value = {}
    ruleStartingSkillsBook.value = {}
    ruleSkillBaseLookup.value = {}
    ruleOriginPath.value = {}
    ruleClassStarterItems.value = {}
    return
  }
  try {
    const schema = await charactersApi.characterSchema(props.activeRuleId, props.gameLanguage || locale.value)
    ruleAttrs.value = Array.isArray(schema.rule_attrs) ? schema.rule_attrs : []
    ruleAttrBudget.value = schema.rule_attrs_total != null ? Number(schema.rule_attrs_total) : undefined
    const schemaRec = schema as unknown as Record<string, unknown>
    ruleClasses.value = Array.isArray(schemaRec.rule_classes) ? (schemaRec.rule_classes as unknown[]).map(String) : []
    const meta = (schemaRec.rule_meta && typeof schemaRec.rule_meta === 'object' ? schemaRec.rule_meta : {}) as Record<string, unknown>
    ruleSkillPools.value = (meta.skill_pools && typeof meta.skill_pools === 'object' ? meta.skill_pools : {}) as Record<string, string[]>
    ruleStartingSkillsBook.value = (meta.starting_skills_book && typeof meta.starting_skills_book === 'object' ? meta.starting_skills_book : {}) as Record<string, string>
    ruleSkillBaseLookup.value = (meta.skill_base_lookup && typeof meta.skill_base_lookup === 'object' ? meta.skill_base_lookup : {}) as Record<string, { base?: number; formula?: string }>
    ruleOriginPath.value = (schemaRec.origin_path && typeof schemaRec.origin_path === 'object' ? schemaRec.origin_path : {}) as Record<string, unknown>
    ruleClassStarterItems.value = (schemaRec.class_starter_items && typeof schemaRec.class_starter_items === 'object' ? schemaRec.class_starter_items : {}) as Record<string, { equipment?: Array<Record<string, unknown>>; inventory?: Array<Record<string, unknown>> }>
    if (ruleAttrs.value.length && Object.keys(formDraft.value.attributes).length === 0) {
      const suggested = suggestAttributesFromSchema(ruleAttrs.value, ruleAttrBudget.value)
      const map: Record<string, number> = {}
      for (const item of suggested) map[item.key] = item.value
      formDraft.value.attributes = map
    }
  } catch {
    ruleAttrs.value = []
    ruleAttrBudget.value = undefined
    ruleClasses.value = []
    ruleSkillPools.value = {}
    ruleStartingSkillsBook.value = {}
    ruleSkillBaseLookup.value = {}
    ruleOriginPath.value = {}
    ruleClassStarterItems.value = {}
  }
}

function hydrateDraftFromSeat(seat: PartyDraft) {
  const attrs: Record<string, number> = seat.attributes ? { ...seat.attributes } : {}
  const skills = Array.isArray(seat.skills)
    ? seat.skills.map(s => ({ name: s.name, value: s.value, ...(s.effect ? { effect: s.effect } : {}) }))
    : []
  formDraft.value = {
    character_name: seat.character_name || '',
    race: seat.race || '',
    class: seat.class || '',
    level: Number(seat.level || 1),
    hp: seat.hp ?? '',
    max_hp: seat.max_hp ?? '',
    background: characterBackstoryOf(seat as unknown as Record<string, unknown>),
    portrait: seat.portrait ? { ...seat.portrait } : null,
    attributes: attrs,
    skills,
    ...(seat.equipment?.length ? { equipment: seat.equipment } : {}),
    ...(seat.inventory?.length ? { inventory: seat.inventory } : {}),
    ...(seat.origin ? { origin: seat.origin } : {}),
  }
}

watch(
  () => [props.open, props.seat, props.activeRuleId] as const,
  ([isOpen, seat]) => {
    if (!isOpen || !seat) return
    syncLibraryAfterSave.value = false
    hydrateDraftFromSeat(seat)
    editorTab.value = props.initialTab === 'builder' && hasAnyBuilder.value ? 'builder' : 'sheet'
    void loadRuleSchema()
  },
  { immediate: true },
)

function rollRandomAttributes() {
  if (!ruleAttrs.value.length) return
  const values = rollLocalAbilitiesForSchema(ruleAttrs.value, ruleAttrBudget.value)
  const next: Record<string, number> = {}
  ruleAttrs.value.forEach((spec, idx) => {
    next[spec.key] = values[idx] ?? Number(spec.min ?? 3)
  })
  formDraft.value.attributes = next
}

async function persistToLibraryIfRequested(patch: Partial<PartyDraft>) {
  if (!syncLibraryAfterSave.value) return
  savingToLibrary.value = true
  try {
    const payload: Record<string, unknown> = {
      character_name: patch.character_name || t('player'),
      rule_id: props.activeRuleId || undefined,
      race: patch.race || '',
      class: patch.class || '',
      level: patch.level || 1,
      hp: patch.hp !== '' && patch.hp !== undefined ? Number(patch.hp) : undefined,
      max_hp: patch.max_hp !== '' && patch.max_hp !== undefined ? Number(patch.max_hp) : undefined,
      background: patch.background || '',
      portrait: patch.portrait || undefined,
      attributes: patch.attributes || {},
      skills: (patch.skills || []).filter(s => String(s.name || '').trim()).map(s => ({
        name: String(s.name).trim(),
        value: Number(s.value) || 0,
        ...(s.effect?.trim() ? { effect: s.effect.trim() } : {}),
      })),
      ...(patch.ruleset_character ? { ruleset_character: patch.ruleset_character } : {}),
    }
    const res = props.seat?.card_id
      ? await charactersApi.updateCard(props.seat.card_id, payload)
      : await charactersApi.createCard(payload)
    const savedCard = ('card' in res && res.card && typeof res.card === 'object' ? res.card : undefined) as Record<string, unknown> | undefined
    const savedId = String(savedCard?.card_id || savedCard?.id || props.seat?.card_id || '')
    if (savedId) {
      patch.card_id = savedId
      emit('card-saved', savedId)
    }
    toast.success(t('saved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    savingToLibrary.value = false
  }
}

async function applySheetChanges() {
  const baseCanonical = seatHasAuth.value && props.seat?.ruleset_character ? props.seat.ruleset_character : undefined
  let rulesetCharacter = baseCanonical
    ? (withRulesetBackstory(baseCanonical, formDraft.value.background) ?? baseCanonical)
    : undefined
  // Origin trace + class-granted gear ride the ruleset_character blob for the
  // engine AND the seat's own fields for the wizard's update path.
  const originExtras: Record<string, unknown> = {}
  if (formDraft.value.origin) originExtras.origin_path = formDraft.value.origin
  if (formDraft.value.equipment?.length) originExtras.equipment = formDraft.value.equipment
  if (formDraft.value.inventory?.length) originExtras.inventory = formDraft.value.inventory
  if (Object.keys(originExtras).length) {
    rulesetCharacter = { ...(rulesetCharacter ?? {}), ...originExtras }
  }
  const patch: Partial<PartyDraft> = {
    character_name: formDraft.value.character_name.trim(),
    race: formDraft.value.race.trim(),
    class: formDraft.value.class.trim(),
    level: Number(formDraft.value.level || 1),
    hp: formDraft.value.hp,
    max_hp: formDraft.value.max_hp,
    background: formDraft.value.background,
    portrait: formDraft.value.portrait ? { ...formDraft.value.portrait } : null,
    attributes: { ...formDraft.value.attributes },
    skills: formDraft.value.skills.filter(s => s.name.trim()).map(s => ({
      name: s.name.trim(),
      value: s.value,
      ...(s.effect?.trim() ? { effect: s.effect.trim() } : {}),
    })),
    ...(formDraft.value.equipment?.length ? { equipment: formDraft.value.equipment } : {}),
    ...(formDraft.value.inventory?.length ? { inventory: formDraft.value.inventory } : {}),
    ...(formDraft.value.origin ? { origin: formDraft.value.origin } : {}),
    ...(rulesetCharacter ? { ruleset_character: rulesetCharacter } : {}),
  }
  await persistToLibraryIfRequested(patch)
  emit('save', patch)
  emit('close')
}

async function onGenericBuilderSubmit(character: Record<string, unknown>, _options?: { targetLevel?: number }) {
  const rec = character
  const canonical = (rec.ruleset_character && typeof rec.ruleset_character === 'object'
    ? rec.ruleset_character
    : undefined) as Record<string, unknown> | undefined
  const patch: Partial<PartyDraft> = {
    character_name: String(rec.character_name || formDraft.value.character_name || ''),
    race: String(rec.race || ''),
    class: String(rec.class || ''),
    level: Number(rec.level || 1),
    hp: rec.hp !== undefined && rec.hp !== null ? Number(rec.hp) : '',
    max_hp: rec.max_hp !== undefined && rec.max_hp !== null ? Number(rec.max_hp) : '',
    background: canonical ? characterBackstoryOf(rec) : (characterBackstoryOf(rec) || formDraft.value.background),
    portrait: (rec.portrait && typeof rec.portrait === 'object' ? rec.portrait : null) as CharacterPortrait | null,
    attributes: (rec.attributes && typeof rec.attributes === 'object' ? rec.attributes : {}) as Record<string, number>,
    skills: Array.isArray(rec.skills)
      ? (rec.skills as Array<Record<string, unknown>>).map(s => ({ name: String(s.name || ''), value: Number(s.value || 0) }))
      : [],
    ruleset_character: canonical,
    preset_id: undefined,
    conversionDecision: 'preset',
  }
  await persistToLibraryIfRequested(patch)
  emit('save', patch)
  emit('close')
}
</script>

<template>
  <DfModal
    :open="open && Boolean(seat)"
    :title="`${t('editCharacterSheet')} · #${seatIndex + 1}`"
    :width="editorTab === 'builder' && hasAuthoritativeBuilder ? 'max-w-5xl' : 'max-w-3xl'"
    @close="emit('close')"
  >
    <div v-if="seat" class="space-y-4">
      <!-- Mode switcher when ruleset supports Generic or Authoritative Character Builder -->
      <div v-if="hasAnyBuilder" class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[var(--border-subtle)]">
        <div class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 gap-1 text-xs">
          <button
            type="button"
            class="h-7 px-3 rounded-lg inline-flex items-center gap-1.5 cursor-pointer transition-colors"
            :class="editorTab === 'sheet' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
            @click="editorTab = 'sheet'"
          >
            <SlidersHorizontal class="h-3.5 w-3.5" />
            <span>{{ t('editCharacterSheet') }}</span>
          </button>
          <button
            type="button"
            class="h-7 px-3 rounded-lg inline-flex items-center gap-1.5 cursor-pointer transition-colors"
            :class="editorTab === 'builder' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
            @click="editorTab = 'builder'"
          >
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('createSeatRuleBuilder') }}</span>
          </button>
        </div>
        <label class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)] cursor-pointer">
          <input v-model="syncLibraryAfterSave" type="checkbox" class="accent-[var(--accent)]" />
          <BookmarkPlus class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('createSeatSyncToLibrary') }}</span>
        </label>
      </div>

      <!-- Tab A: Ruleset Authoritative / Generic Character Builder -->
      <GenericCharacterBuilder
        v-if="editorTab === 'builder' && hasGenericBuilder"
        :key="`${activeRuleId}:${gameLanguage || locale}`"
        :rule-id="activeRuleId"
        :language="gameLanguage || locale"
        @submit="onGenericBuilderSubmit"
        @cancel="editorTab = 'sheet'"
      />
      <component
        :is="authoritativeBuilder"
        v-else-if="editorTab === 'builder' && hasAuthoritativeBuilder"
        :key="`${activeRuleId}:${gameLanguage || locale}`"
        :rule-id="activeRuleId"
        :language="gameLanguage || locale"
        :initial-name="formDraft.character_name"
        :initial-background="formDraft.background"
        :initial-portrait="formDraft.portrait"
        @submit="onGenericBuilderSubmit"
        @cancel="editorTab = 'sheet'"
      />

      <!-- Tab B: Full Character Sheet Editor -->
      <template v-else>
        <!-- Authoritative summary banner if seat already holds a compatible ruleset build -->
        <div
          v-if="authSummary"
          class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/35 p-3 space-y-2 text-xs"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="inline-flex items-center gap-1.5 font-semibold text-[var(--accent-strong)]">
              <ShieldCheck class="h-4 w-4" />
              <span>{{ t('createSeatAuthoritativeReady') }} · Lv.{{ authSummary.level }}</span>
              <span v-if="authSummary.hp !== undefined" class="font-mono text-[var(--text-primary)]">
                HP {{ authSummary.hp }}/{{ authSummary.maxHp ?? authSummary.hp }}
              </span>
              <span v-if="authSummary.ac !== undefined" class="font-mono text-[var(--text-secondary)]">AC {{ authSummary.ac }}</span>
            </span>
            <DfButton v-if="hasAnyBuilder" size="xs" variant="outline" @click="editorTab = 'builder'">
              <Sparkles class="h-3 w-3" />
              <span>{{ t('createSeatRebuildWithRule') }}</span>
            </DfButton>
          </div>
          <div v-if="authSummary.attrs.length" class="flex flex-wrap gap-1.5">
            <span
              v-for="a in authSummary.attrs"
              :key="a.key"
              class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[11px] text-[var(--text-secondary)]"
            >
              {{ a.key }} {{ a.val }}
            </span>
          </div>
        </div>

        <div v-if="!authSummary && ruleAttrs.length" class="flex flex-wrap items-center justify-between gap-2 text-xs">
          <label class="inline-flex items-center gap-1.5 text-[var(--text-secondary)] cursor-pointer">
            <input v-model="syncLibraryAfterSave" type="checkbox" class="accent-[var(--accent)]" />
            <BookmarkPlus class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('createSeatSyncToLibrary') }}</span>
          </label>
          <DfButton size="xs" variant="outline" @click="rollRandomAttributes">
            <Dices class="h-3.5 w-3.5" />
            <span>{{ t('rollAbilitiesAction') }}</span>
          </DfButton>
        </div>

        <CharacterSheetForm
          v-model="formDraft"
          :mode="authSummary ? 'play-authoritative' : 'play-free'"
          :rule-id="activeRuleId"
          :rule-attributes="ruleAttrs"
          :attribute-budget="ruleAttrBudget"
          :rule-classes="ruleClasses"
          :skill-pools="ruleSkillPools"
          :skill-base-lookup="ruleSkillBaseLookup"
          :origin-path="ruleOriginPath"
          :class-starter-items="ruleClassStarterItems"
          :starting-skills-book="ruleStartingSkillsBook"
        />
      </template>
    </div>

    <template v-if="editorTab === 'sheet'" #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="savingToLibrary" @click="applySheetChanges">
        {{ t('apply') }}
      </DfButton>
    </template>
  </DfModal>
</template>
