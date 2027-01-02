<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { AlertTriangle, ChevronDown, ChevronUp, Edit3, Plus, ShieldCheck, Sparkles, Trash2, Upload, User, Users } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import CreateAiSeatConfig from './CreateAiSeatConfig.vue'
import CreateSeatEditorModal from './CreateSeatEditorModal.vue'
import { CREATE_SECTION_PANEL_CLASS } from './createSectionPanel'
import InitialCastEditor from '@/features/gal/InitialCastEditor.vue'
import type { InitialCastDraft } from '@/features/gal/initialCast'
import type { AiProvider, CharacterCard, CharacterPortrait } from '@/api/types'
import type { CreateAiSeatDraft } from '@/features/create/createAiSeat'
import { canonicalHasCompatibleRule, syncSeatBackstory } from '@/features/create/createDraftStorage'
import { roomPasswordProblem, roomPasswordProblemMessage } from '@/features/create/roomPassword'
import type { RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { useAppLocale } from '@/lib/i18n'
import { localizeAttrKey } from '@/lib/ruleDisplay'

export interface PartyDraft {
  id: string
  character_name: string
  race: string
  class: string
  background: string
  level?: number
  hp?: number | string
  max_hp?: number | string
  portrait?: CharacterPortrait | null
  attributes?: Record<string, number>
  skills?: Array<{ name: string; value: number | string; effect?: string }>
  ruleset_character?: Record<string, unknown>
  profile?: Record<string, string>
  card_id?: string
  preset_id?: string
  control: 'human' | 'ai' | 'unclaimed'
  ai_seat?: CreateAiSeatDraft
  /** Explicit user decision when a selected card lacks an authoritative blueprint for the active ruleset. */
  conversionDecision?: 'preset' | 'keep'
}

const initialCast = defineModel<InitialCastDraft[]>('initialCast', { default: () => [] })

const props = defineProps<{
  party: PartyDraft[]
  cards: CharacterCard[]
  ruleBuilder: RuleBuilderDiscovery
  soloMode: boolean
  openRoom: boolean
  roomPassword: string
  isGalRule: boolean
  activeRuleId: string
  activeRulesetRuntimeId?: string
  gameLanguage: string
  importEmbeddedLore: boolean
  aiProviders: AiProvider[]
}>()

const emit = defineEmits<{
  'update:soloMode': [val: boolean]
  'update:openRoom': [val: boolean]
  'update:roomPassword': [val: string]
  'update:importEmbeddedLore': [val: boolean]
  'add-seat': []
  'remove-seat': [index: number]
  'cycle-control': [index: number]
  'apply-card': [index: number, cardId: string]
  'update-seat': [index: number, patch: Partial<PartyDraft>]
  'refresh-cards': []
  'review-seat': [index: number]
  'import-st': [file: File]
}>()

const router = useRouter()
const { t } = useAppLocale()
const stInput = ref<HTMLInputElement | null>(null)
const castExpanded = ref(false)
const editorState = ref<{ open: boolean; seatIndex: number; tab: 'sheet' | 'builder' }>({
  open: false,
  seatIndex: -1,
  tab: 'sheet',
})
const editingSeat = computed(() => (editorState.value.seatIndex >= 0 ? props.party[editorState.value.seatIndex] || null : null))

function updateSeatBackstory(seat: PartyDraft, value: string) {
  syncSeatBackstory(seat, props.activeRuleId, value, props.cards)
}

function openSeatEditor(idx: number, tab: 'sheet' | 'builder' = 'sheet') {
  editorState.value = { open: true, seatIndex: idx, tab }
}

defineExpose({ openSeatEditor })

const requiresAuthoritative = computed(() => Boolean(props.ruleBuilder.supported && !props.ruleBuilder.genericChoices))

function seatHasCompatibleAuth(seat: PartyDraft): boolean {
  return canonicalHasCompatibleRule(seat.ruleset_character, props.activeRuleId)
}

function seatNeedsAuthoritativeSetup(seat: PartyDraft): boolean {
  return requiresAuthoritative.value && !seatHasCompatibleAuth(seat) && !seat.preset_id
}

function seatAttrChips(seat: PartyDraft): Array<{ label: string; value: number }> {
  const raw = seat.attributes && Object.keys(seat.attributes).length
    ? seat.attributes
    : ((seat.ruleset_character?.abilities || seat.ruleset_character?.attributes || {}) as Record<string, unknown>)
  return Object.entries(raw)
    .map(([k, v]) => ({ label: localizeAttrKey(k, t), value: Number(v) }))
    .filter(item => Number.isFinite(item.value))
    .slice(0, 6)
}

function seatHpLabel(seat: PartyDraft): string {
  if (seat.hp !== undefined && seat.hp !== '') {
    const max = seat.max_hp !== undefined && seat.max_hp !== '' ? seat.max_hp : seat.hp
    return `HP ${seat.hp}/${max}`
  }
  const res = (seat.ruleset_character?.resources && typeof seat.ruleset_character.resources === 'object'
    ? seat.ruleset_character.resources
    : null) as Record<string, unknown> | null
  if (res && res.hp !== undefined) return `HP ${res.hp}/${res.max_hp ?? res.hp}`
  return ''
}

const passwordWarning = computed(() => {
  if (props.soloMode || props.openRoom || !props.roomPassword) return ''
  const problem = roomPasswordProblem(props.roomPassword)
  if (!problem) return ''
  const [key, params] = roomPasswordProblemMessage(problem)
  return t(key, params)
})

function controlLabel(mode: PartyDraft['control']): string {
  if (mode === 'ai') return t('seatControlAi')
  if (mode === 'unclaimed') return t('seatControlUnclaimed')
  return t('seatControlHuman')
}

function seatNeedsReviewBadge(seat: PartyDraft): boolean {
  if (!props.ruleBuilder.supported || !seat.card_id || seat.conversionDecision || seatHasCompatibleAuth(seat)) return false
  const card = props.cards.find(c => String(c.card_id || c.id) === seat.card_id)
  if (!card) return false
  const hasAuth = Boolean((card as Record<string, unknown>).ruleset_character)
  const cardRule = String(card.rule_id || '').trim()
  return !hasAuth || Boolean(cardRule && props.activeRuleId && cardRule !== props.activeRuleId)
}

function onPickSt(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (file) emit('import-st', file)
}
</script>

<template>
  <div class="space-y-4">
    <input ref="stInput" type="file" accept=".json,.png,application/json,image/png" class="hidden" @change="onPickSt" />

    <!-- Solo vs Multiplayer Room Setting -->
    <div :class="[CREATE_SECTION_PANEL_CLASS, 'space-y-3']">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <span class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('playMode') }}</span>
        <div class="grid grid-cols-2 gap-2 w-full sm:w-auto sm:min-w-[260px]">
          <button
            type="button"
            class="h-9 px-3 rounded-xl border flex items-center justify-center gap-2 text-xs font-semibold cursor-pointer transition-colors"
            :class="soloMode ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
            @click="emit('update:soloMode', true)"
          >
            <User class="h-3.5 w-3.5" /><span>{{ t('soloMode') }}</span>
          </button>
          <button
            type="button"
            :disabled="isGalRule"
            class="h-9 px-3 rounded-xl border flex items-center justify-center gap-2 text-xs font-semibold transition-colors disabled:opacity-45 disabled:cursor-not-allowed cursor-pointer"
            :class="!soloMode ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
            @click="!isGalRule && emit('update:soloMode', false)"
          >
            <Users class="h-3.5 w-3.5" /><span>{{ t('multiplayerMode') }}</span>
          </button>
        </div>
      </div>
      <p v-if="isGalRule" class="text-[11.5px] text-[var(--text-muted)]">{{ t('galSoloLockedHint') }}</p>

      <div v-if="!soloMode" class="space-y-3 pt-1 border-t border-[var(--border-subtle)]/70">
        <div class="flex items-center justify-between gap-3">
          <div class="space-y-0.5">
            <span class="block text-xs font-medium text-[var(--text-primary)]">{{ t('roomOpen') }}</span>
            <span class="block text-[11px] text-[var(--text-muted)]">{{ t('roomPasswordHelp') }}</span>
          </div>
          <DfSwitch :model-value="openRoom" :label="t('roomOpen')" @update:model-value="emit('update:openRoom', $event)" />
        </div>
        <div v-if="!openRoom" class="max-w-md space-y-1">
          <label class="text-xs text-[var(--text-secondary)]">{{ t('roomPasswordLabel') }}</label>
          <DfInput
            :model-value="roomPassword"
            type="password"
            autocomplete="new-password"
            :placeholder="t('roomPasswordPlaceholder')"
            @update:model-value="emit('update:roomPassword', String($event))"
          />
          <p v-if="passwordWarning" class="text-[11.5px] text-[var(--warning)]">{{ passwordWarning }}</p>
        </div>
      </div>
    </div>

    <!-- Authoritative Rule Builder Guide Banner -->
    <div
      v-if="requiresAuthoritative"
      class="rounded-xl border border-[var(--accent-border)]/65 bg-[var(--accent-soft)]/30 p-3.5 flex items-start gap-2.5 text-xs"
    >
      <Sparkles class="h-4 w-4 text-[var(--accent-strong)] shrink-0 mt-0.5" />
      <div class="space-y-1 text-[var(--text-secondary)] leading-relaxed">
        <strong class="block text-[var(--text-primary)]">{{ t('partyAuthRuleGuideTitle') }}</strong>
        <p>{{ t('partyAuthRuleGuideDesc') }}</p>
      </div>
    </div>

    <!-- Roster Panel -->
    <section :class="[CREATE_SECTION_PANEL_CLASS, 'space-y-3']">
    <!-- Roster Toolbar -->
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('party') }} ({{ party.length }})</h3>
      <div class="flex flex-wrap items-center gap-2">
        <label class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)]">
          <DfSwitch :model-value="importEmbeddedLore" :label="t('lorebook')" @update:model-value="emit('update:importEmbeddedLore', $event)" />
          <span>{{ t('lorebook') }}</span>
        </label>
        <DfButton size="xs" variant="ghost" @click="router.push('/characters')">
          <Users class="h-3.5 w-3.5" /><span>{{ t('characterManagement') }}</span>
        </DfButton>
        <DfButton size="xs" variant="outline" @click="stInput?.click()">
          <Upload class="h-3.5 w-3.5" /><span>SillyTavern PNG/JSON</span>
        </DfButton>
        <DfButton size="xs" variant="primary" @click="emit('add-seat')">
          <Plus class="h-3.5 w-3.5" /><span>{{ t('player') }}</span>
        </DfButton>
      </div>
    </div>

    <!-- Seat Cards -->
    <div class="space-y-3">
      <article
        v-for="(seat, idx) in party"
        :key="seat.id"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div v-if="ruleBuilder.quickPresets.length && !seat.card_id" class="w-full mb-1 flex flex-wrap items-center gap-1.5">
            <span class="text-[11px] font-medium text-[var(--accent-strong)]">{{ t('chooseTemplate') }}:</span>
            <button
              v-for="preset in ruleBuilder.quickPresets"
              :key="preset.id"
              type="button"
              class="h-8 sm:h-6 px-2.5 sm:px-2 rounded-md border text-[11px] cursor-pointer transition-colors"
              :class="seat.preset_id === preset.id
                ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
              @click="seat.preset_id = seat.preset_id === preset.id ? undefined : preset.id"
            >
              {{ preset.name }}
            </button>
          </div>
          <div class="flex flex-wrap items-center gap-2.5 min-w-0">
            <button
              type="button"
              class="shrink-0 rounded-full cursor-pointer focus:outline-none ring-2 ring-[var(--border-subtle)] hover:ring-[var(--accent-strong)] transition-all"
              :title="t('editCharacterSheet')"
              @click="openSeatEditor(idx, 'sheet')"
            >
              <PortraitImage
                :portrait="seat.portrait"
                :rule-id="activeRuleId"
                :seed="seat.character_name || seat.id"
                :name="seat.character_name"
                :size="36"
              />
            </button>
            <span class="text-xs font-bold text-[var(--accent-strong)]">#{{ idx + 1 }}</span>
            <span
              v-if="seatHasCompatibleAuth(seat)"
              class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--success-soft)] text-[11px] font-medium text-[var(--success)]"
            >
              <ShieldCheck class="h-3 w-3" /><span>{{ t('createSeatAuthoritativeReady') }}</span>
            </span>
            <span
              v-else-if="requiresAuthoritative && seat.preset_id"
              class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--accent-soft)] text-[11px] font-medium text-[var(--accent-strong)]"
            >
              <Sparkles class="h-3 w-3" /><span>{{ t('partySeatPresetReady') }}</span>
            </span>
            <button
              v-if="seatNeedsReviewBadge(seat)"
              type="button"
              class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--warning-soft)] text-[11px] font-medium text-[var(--warning)] cursor-pointer"
              @click="emit('review-seat', idx)"
            >
              <AlertTriangle class="h-3 w-3" /><span>{{ t('cardNeedsRuleConversion') }}</span>
            </button>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <DfButton size="xs" variant="outline" @click="openSeatEditor(idx, 'sheet')">
              <Edit3 class="h-3.5 w-3.5" /><span>{{ t('editCharacterSheet') }}</span>
            </DfButton>
            <DfButton v-if="ruleBuilder.supported" size="xs" variant="accent-soft" @click="openSeatEditor(idx, 'builder')">
              <Sparkles class="h-3.5 w-3.5" /><span>{{ t('createSeatRuleBuilder') }}</span>
            </DfButton>
            <button
              type="button"
              class="h-7 px-2.5 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[11px] font-medium text-[var(--accent-strong)] cursor-pointer"
              :title="t('controlSwitchHint', { mode: controlLabel(seat.control) })"
              :aria-label="t('controlSwitchHint', { mode: controlLabel(seat.control) })"
              @click="emit('cycle-control', idx)"
            >
              {{ controlLabel(seat.control) }}
            </button>
            <div v-if="cards.length" class="inline-flex max-w-[180px]">
              <DfSelect
                size="xs"
                class="h-7 rounded-lg pl-2 text-xs"
                :aria-label="t('sharedCharacterLibrary')"
                :model-value="seat.card_id || ''"
                @update:model-value="emit('apply-card', idx, String($event))"
              >
                <option value="">{{ t('sharedCharacterLibrary') }}…</option>
                <option v-for="c in cards" :key="String(c.card_id || c.id)" :value="String(c.card_id || c.id)">
                  {{ c.character_name }}{{ c.class ? ` · ${c.class}` : '' }}
                </option>
              </DfSelect>
            </div>
            <button
              v-if="party.length > 1"
              type="button"
              class="ml-1 sm:ml-0 h-9 w-9 sm:h-7 sm:w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer"
              :aria-label="t('createPartyRemoveSeat')"
              @click="emit('remove-seat', idx)"
            >
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
        <!-- Actionable Guidance Strip when Authoritative Seat Has Neither Build Nor Preset -->
        <div
          v-if="seatNeedsAuthoritativeSetup(seat)"
          class="rounded-lg border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)] px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-[11.5px]"
        >
          <span class="inline-flex items-center gap-1.5 text-[var(--warning)] font-medium">
            <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
            <span>{{ t('partySeatAuthMissingHint') }}</span>
          </span>
          <div class="flex flex-wrap items-center gap-1.5">
            <DfButton
              v-if="ruleBuilder.quickPresets.length"
              size="xs"
              variant="outline"
              @click="seat.preset_id = ruleBuilder.quickPresets[0]!.id; seat.conversionDecision = seat.card_id ? 'preset' : undefined"
            >
              <Sparkles class="h-3 w-3" /><span>{{ t('partySeatApplyQuickPreset') }}</span>
            </DfButton>
            <DfButton size="xs" variant="primary" @click="openSeatEditor(idx, 'builder')">
              <Sparkles class="h-3 w-3" /><span>{{ t('createSeatRuleBuilder') }}</span>
            </DfButton>
          </div>
        </div>
        <!-- Live Stat & Skill Summary Strip -->
        <div
          v-if="seatHpLabel(seat) || seatAttrChips(seat).length || (seat.skills && seat.skills.length)"
          class="flex flex-wrap items-center gap-1.5 text-[11px]"
        >
          <span v-if="seat.level && seat.level > 1" class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[var(--accent-strong)]">
            Lv.{{ seat.level }}
          </span>
          <span v-if="seatHpLabel(seat)" class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[var(--success)]">
            {{ seatHpLabel(seat) }}
          </span>
          <span
            v-for="a in seatAttrChips(seat)"
            :key="a.label"
            class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[var(--text-secondary)]"
          >
            {{ a.label }} {{ a.value }}
          </span>
          <span
            v-if="seat.skills && seat.skills.length"
            class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[var(--text-muted)]"
          >
            {{ t('skills') }} ×{{ seat.skills.length }}
          </span>
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
          <DfInput v-model="seat.character_name" :placeholder="t('characterNamePlaceholder')" />
          <DfInput v-model="seat.race" :placeholder="t('originIdentity')" />
          <DfInput v-model="seat.class" :placeholder="t('classRole')" />
        </div>
        <DfTextarea
          :model-value="seat.background"
          :rows="2"
          :placeholder="t('background')"
          :aria-label="t('background')"
          class="rounded-lg p-2.5 text-xs"
          @update:model-value="updateSeatBackstory(seat, String($event))"
        />
        <CreateAiSeatConfig
          v-if="seat.control === 'ai'"
          :providers="aiProviders"
          :model-value="seat.ai_seat"
          @update:model-value="emit('update-seat', idx, { ai_seat: $event })"
        />
      </article>
    </div>
    </section>

    <!-- Optional Preset NPC Cast (initial_cast) -->
    <section :class="[CREATE_SECTION_PANEL_CLASS, 'space-y-3']">
      <div class="flex items-center justify-between gap-2">
        <div class="flex items-center gap-2 min-w-0">
          <span class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('galCastOptionalToggleTitle') }}</span>
          <DfBadge v-if="initialCast.length" variant="accent" size="sm">{{ initialCast.length }}</DfBadge>
        </div>
        <DfButton
          size="xs"
          variant="ghost"
          :aria-expanded="castExpanded || initialCast.length > 0"
          data-testid="toggle-optional-cast-btn"
          @click="castExpanded = !castExpanded"
        >
          <component :is="castExpanded ? ChevronUp : ChevronDown" class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ castExpanded ? t('collapse') : t('expand') }}</span>
        </DfButton>
      </div>
      <InitialCastEditor
        v-if="castExpanded || initialCast.length > 0"
        v-model="initialCast"
        compact
        :cards="cards"
        :language="gameLanguage"
        :import-embedded-lore="importEmbeddedLore"
        @refresh-cards="emit('refresh-cards')"
      />
    </section>

    <CreateSeatEditorModal
      :open="editorState.open"
      :seat="editingSeat"
      :seat-index="editorState.seatIndex"
      :active-rule-id="activeRuleId"
      :ruleset-id="activeRulesetRuntimeId"
      :game-language="gameLanguage"
      :rule-builder="ruleBuilder"
      :initial-tab="editorState.tab"
      @close="editorState.open = false"
      @save="emit('update-seat', editorState.seatIndex, $event)"
      @card-saved="emit('refresh-cards')"
    />
  </div>
</template>
