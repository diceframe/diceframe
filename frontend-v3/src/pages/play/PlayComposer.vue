<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  ChevronDown, ChevronUp, Compass, Dices, Eye, MessageCircleQuestion, MessageSquare,
  Mic, MicOff, Send, Shield, Sparkles, Swords, X,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { ApiError, errorMessage } from '@/api/client'
import type { TableSurfaceProjection } from '@/api/types'
import ActionRecoveryBanner from '@/features/play/recovery/ActionRecoveryBanner.vue'
import { clearActionRecovery, useActionRecovery, writeActionRecovery, type ActionRecoveryIdentity, type ActionRecoveryRecord } from '@/features/play/recovery/useActionRecovery'
import PlayPreviewBanner from './PlayPreviewBanner.vue'
import { composerDraftKey, composerRecoveryRecord, isSameComposerSeat } from './composerDraft'
import PartyCommandPopover from '@/features/play/PartyCommandPopover.vue'
import type { RulesetPlayToolAction } from '@/features/rulesets/uiRegistry'
import PlayComposerToolsMenu from './PlayComposerToolsMenu.vue'
import { useAppLocale } from '@/lib/i18n'
import { useVoiceInput } from '@/lib/voice'

export interface ActionSubmitResult {
  ok: boolean
  code?: string
  message?: string
}

const props = withDefaults(defineProps<{
  gameKey: string
  runId?: string
  actorId?: string
  roundNumber?: number
  quickActions: Array<string | { label: string; text?: string; action?: string }>
  actionDeck?: NonNullable<TableSurfaceProjection['action_deck']>
  skills?: Array<{ name: string; value?: number }>
  directorArmed?: boolean
  directorText?: string
  gmTitle: string
  aiTeammates?: Array<{ user_id: string; character_name?: string }>
  gameLanguage?: string
  isGm?: boolean
  isPreview?: boolean
  delegate?: boolean
  paused?: boolean
  lifecycleLocked?: boolean
  submitting?: boolean
  boardOpen?: boolean
  showCombatBtn?: boolean
  combatActive?: boolean
  combatStateVersion?: number
  extraToolsActions?: readonly RulesetPlayToolAction[]
  submitHandler?: (text: string, selectedSkill?: string) => Promise<ActionSubmitResult>
  combatSubmitHandler?: (text: string) => Promise<ActionSubmitResult>
}>(), {
  isGm: false,
  isPreview: false,
  delegate: false,
  combatStateVersion: 0,
})

const emit = defineEmits<{
  submit: [text: string, selectedSkill?: string]
  refresh: []
  'clear-director': []
  'free-roll': []
  'ask-gm': []
  'open-director': []
  'open-ruleset': []
  'open-workbench': []
  'open-payment': []
  'open-preferences': []
  'toggle-delegate': []
  'trigger-tool-action': [id: string]
}>()

const FIRST_TURN_KEY = 'diceframe:onboarding:first-turn:v1'
const { t } = useAppLocale()

const draft = ref('')
const selectedSkill = ref('')
const showSuggestions = ref(typeof window === 'undefined' ? true : window.innerWidth >= 640)
const localBusy = ref(false)
const firstTurnDone = ref(false)
try { firstTurnDone.value = localStorage.getItem(FIRST_TURN_KEY) === 'done' } catch { /* ignore */ }
const showFirstTurnTip = computed(() =>
  !firstTurnDone.value && !readOnlyPreview.value && !props.combatActive && Number(props.roundNumber || 1) <= 1,
)
function dismissFirstTurnTip() {
  firstTurnDone.value = true
  try { localStorage.setItem(FIRST_TURN_KEY, 'done') } catch { /* ignore */ }
}
const textareaRef = ref<HTMLTextAreaElement | null>(null)

const recoveryIdentity = computed<ActionRecoveryIdentity>(() => ({
  gameKey: props.gameKey || '',
  runId: String(props.runId || 'default'),
  actorId: String(props.actorId || 'viewer'),
  round: Math.max(0, Number(props.roundNumber || 0)),
}))

const { snapshot, save: saveRecovery, read: readRecovery, clear: clearRecovery } = useActionRecovery(recoveryIdentity)
const recovery = computed(() => snapshot.value?.recovery || null)
const requiresRefresh = computed(() => recovery.value?.kind === 'refresh')
const readOnlyPreview = computed(() => Boolean(props.isPreview && !props.delegate))
const isBusy = computed(() => Boolean(props.submitting || localBusy.value))
const inputDisabled = computed(() => readOnlyPreview.value || Boolean(props.lifecycleLocked) || isBusy.value || requiresRefresh.value)

const voice = useVoiceInput((transcript) => {
  draft.value = draft.value.trim() ? `${draft.value.trim()} ${transcript}` : transcript
})

watch(
  () => [props.gameKey, props.runId, props.actorId, props.roundNumber] as const,
  ([key]) => {
    if (!key) {
      draft.value = ''
      return
    }
    const snap = readRecovery()
    if (snap?.recovery && snap?.draft) {
      draft.value = snap.draft
      return
    }
    try {
      draft.value = localStorage.getItem(composerDraftKey(recoveryIdentity.value)) || ''
    } catch {
      draft.value = ''
    }
  },
  { immediate: true },
)

watch(draft, (val) => {
  if (!props.gameKey) return
  const key = composerDraftKey(recoveryIdentity.value)
  try {
    if (val) localStorage.setItem(key, val)
    else localStorage.removeItem(key)
  } catch { /* ignore */ }
  if (recovery.value) {
    saveRecovery(val, recovery.value)
  }
})

interface HandCardItem {
  id: string
  label: string
  text: string
  skillKey: string
  meta: string
  tone: string
  icon?: unknown
}

const handCards = computed<HandCardItem[]>(() => {
  if (props.actionDeck?.length) {
    return props.actionDeck.map(card => ({
      id: card.id,
      label: card.title,
      text: card.composer_prefill?.text || card.title,
      skillKey: card.composer_prefill?.skill_key || '',
      meta: [card.formula_hint, card.cost_label].filter(Boolean).join(' · '),
      tone: card.tone || 'default',
    }))
  }
  const quick = (props.quickActions || [])
    .map((item, idx) =>
      typeof item === 'string'
        ? { id: `q-${idx}`, label: item, text: item, skillKey: '', meta: '', tone: 'default' }
        : { id: `q-${idx}`, label: item.label, text: item.text || item.action || item.label, skillKey: '', meta: '', tone: 'default' },
    )
    .filter(item => item.label)
  if (quick.length) return quick

  return [
    { id: 'def-1', label: t('quickActObserve'), text: t('defaultActObserve'), skillKey: '', meta: '', tone: 'default', icon: Eye },
    { id: 'def-2', label: t('quickActExplore'), text: t('defaultActInspect'), skillKey: '', meta: '', tone: 'default', icon: Compass },
    { id: 'def-3', label: t('quickActTalk'), text: t('defaultActTalk'), skillKey: '', meta: '', tone: 'default', icon: MessageSquare },
    { id: 'def-4', label: t('quickActPrepare'), text: t('defaultActRest'), skillKey: '', meta: '', tone: 'default', icon: Shield },
  ]
})

function removeDraftStorage(identity: ActionRecoveryIdentity) {
  const key = composerDraftKey(identity)
  if (!key) return
  try { localStorage.removeItem(key) } catch { /* ignore */ }
}
function clearDraftAndRecovery() {
  draft.value = ''; selectedSkill.value = ''; clearRecovery(); removeDraftStorage(recoveryIdentity.value)
}
function prepareSubmission(submittedText: string) {
  clearRecovery()
  if (draft.value.trim() === submittedText) draft.value = ''
}
function settleSubmittedSuccess(submittedIdentity: ActionRecoveryIdentity, submittedText: string) {
  const current = recoveryIdentity.value
  clearActionRecovery(submittedIdentity); removeDraftStorage(submittedIdentity)
  if (!isSameComposerSeat(current, submittedIdentity)) return
  dismissFirstTurnTip()
  // The draft is normally already cleared on submit; keep an untouched draft intact
  // only if it still equals what was sent (round may have advanced meanwhile).
  if (!draft.value.trim() || draft.value.trim() === submittedText) clearDraftAndRecovery()
  else saveRecovery(draft.value, recovery.value)
}
function settleSubmittedFailure(submittedIdentity: ActionRecoveryIdentity, submittedText: string, record: ActionRecoveryRecord) {
  if (isSameComposerSeat(recoveryIdentity.value, submittedIdentity)) {
    if (recoveryIdentity.value.round !== submittedIdentity.round) clearActionRecovery(submittedIdentity)
    if (!draft.value.trim()) draft.value = submittedText
    saveRecovery(submittedText, record)
  } else {
    writeActionRecovery(submittedIdentity, submittedText, record)
  }
}
function failSubmission(submittedIdentity: ActionRecoveryIdentity, submittedText: string, code?: string, message?: string) {
  settleSubmittedFailure(submittedIdentity, submittedText, composerRecoveryRecord(code, message, t('requestFailed')))
}

async function send() {
  const val = draft.value.trim()
  if (!val || inputDisabled.value) return
  const submittedIdentity: ActionRecoveryIdentity = { ...recoveryIdentity.value }
  const submittedText = val
  const selectedSkillAtSend = selectedSkill.value || undefined

  // P1-08: Combat mode submits authoritative `combat.message` through the shared gameplay pipeline
  if (props.combatActive) {
    if (!props.combatSubmitHandler) return
    localBusy.value = true
    prepareSubmission(submittedText)
    try {
      const result = await props.combatSubmitHandler(val)
      if (result.ok) settleSubmittedSuccess(submittedIdentity, submittedText)
      else failSubmission(submittedIdentity, submittedText, result.code, result.message)
    } catch (err) {
      failSubmission(submittedIdentity, submittedText, err instanceof ApiError ? err.code : undefined, errorMessage(err))
    } finally {
      localBusy.value = false
    }
    return
  }

  // P0-12: keep the submitted text recoverable, but clear the composer immediately.
  if (props.submitHandler) {
    localBusy.value = true
    prepareSubmission(submittedText)
    try {
      const result = await props.submitHandler(val, selectedSkillAtSend)
      if (result.ok) settleSubmittedSuccess(submittedIdentity, submittedText)
      else failSubmission(submittedIdentity, submittedText, result.code, result.message)
    } catch (err) {
      failSubmission(submittedIdentity, submittedText, err instanceof ApiError ? err.code : undefined, errorMessage(err))
    } finally {
      localBusy.value = false
    }
    return
  }

  dismissFirstTurnTip()
  emit('submit', val, selectedSkillAtSend)
}

function handleRecoveryRefresh() {
  clearRecovery()
  emit('refresh')
}

function focusInput() {
  textareaRef.value?.focus()
}

function useCard(text: string, skillKey = '') {
  if (inputDisabled.value) return
  selectedSkill.value = skillKey
  // Quick actions prefill the composer: the latest clicked action replaces the
  // previous prefill instead of appending to it.
  draft.value = text
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    void send()
  }
}
</script>

<template>
  <div data-guide-target="play-composer" class="shrink-0 border-t border-[var(--border-subtle)] bg-[var(--glass-bg-strong)] backdrop-blur-xl px-3 sm:px-4 md:px-6 pt-2 sm:pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
    <div class="mx-auto w-full max-w-[840px] space-y-1.5 sm:space-y-2.5">
      <!-- Director Steer Armed Banner (GM-visible) -->
      <div
        v-if="isGm && directorArmed"
        class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] px-3 py-1.5 flex items-center justify-between gap-2 text-xs text-[var(--accent-strong)]"
      >
        <span class="inline-flex items-center gap-1.5 min-w-0 truncate">
          <Compass class="h-3.5 w-3.5 shrink-0" />
          <strong class="shrink-0">{{ t('directorSteerActive') }}</strong>
          <span v-if="directorText" class="text-[var(--text-secondary)] truncate">· {{ directorText }}</span>
        </span>
        <button
          type="button"
          class="shrink-0 inline-flex items-center gap-1 text-[11px] hover:underline cursor-pointer"
          @click="emit('clear-director')"
        >
          <X class="h-3 w-3" />
          <span>{{ t('directorClear') }}</span>
        </button>
      </div>

      <!-- High-Frequency Turn Controls Bar (single-row scrollable on narrow screens, wrapped on desktop) -->
      <div class="flex items-center gap-1.5 sm:gap-2 flex-nowrap sm:flex-wrap sm:justify-between overflow-x-auto sm:overflow-visible df-no-scrollbar">
        <div class="flex items-center gap-1.5 sm:gap-2 shrink-0">
          <span
            v-if="combatActive"
            class="h-7 px-2.5 rounded-lg border border-[var(--danger)]/45 bg-[var(--danger-soft)] text-[11px] font-bold text-[var(--danger)] inline-flex items-center gap-1.5 shrink-0 whitespace-nowrap"
          >
            <Swords class="h-3.5 w-3.5" />
            <span>{{ t('combatModeTitle') }}</span>
          </span>
          <button
            v-else
            type="button"
            :aria-pressed="showSuggestions"
            class="h-8 px-2.5 sm:px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] inline-flex items-center gap-1 cursor-pointer shrink-0 whitespace-nowrap"
            @click="showSuggestions = !showSuggestions"
          >
            <span>{{ t('quickActions') }}</span>
            <ChevronUp v-if="showSuggestions" class="h-3.5 w-3.5" />
            <ChevronDown v-else class="h-3.5 w-3.5" />
          </button>
          <select
            v-if="skills?.length && !combatActive"
            v-model="selectedSkill"
            class="h-8 max-w-[128px] sm:max-w-[160px] shrink-0 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-[16px] sm:text-xs text-[var(--text-secondary)] outline-none focus:border-[var(--accent-border)]"
          >
            <option value="">{{ t('selectedSkillAuto') }}</option>
            <option v-for="sk in skills" :key="sk.name" :value="sk.name">
              {{ sk.name }}{{ sk.value !== undefined ? ` (${sk.value})` : '' }}
            </option>
          </select>
          <span v-if="paused" class="text-xs text-[var(--warning)] font-medium shrink-0 whitespace-nowrap">
            {{ t('gamePausedHint') }}
          </span>
        </div>

        <div class="flex items-center gap-1.5 shrink-0">
          <button
            v-if="showCombatBtn && !combatActive"
            type="button"
            class="h-8 px-2.5 sm:px-3 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] text-xs font-semibold text-[var(--accent-strong)] hover:brightness-110 inline-flex items-center gap-1.5 cursor-pointer shrink-0 whitespace-nowrap"
            @click="emit('open-ruleset')"
          >
            <Swords class="h-3.5 w-3.5" />
            <span>{{ t('combatToolsBtn') }}</span>
          </button>
          <button
            type="button"
            class="h-8 px-2.5 sm:px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] inline-flex items-center gap-1.5 cursor-pointer shrink-0 whitespace-nowrap"
            @click="emit('free-roll')"
          >
            <Dices class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('freeRoll') }}</span>
          </button>
          <button
            type="button"
            class="h-8 px-2.5 sm:px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] inline-flex items-center gap-1.5 cursor-pointer shrink-0 whitespace-nowrap"
            @click="emit('ask-gm')"
          >
            <MessageCircleQuestion class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('askGmWithTitle', { title: gmTitle }) }}</span>
          </button>
          <button
            v-if="isGm"
            type="button"
            class="hidden sm:inline-flex h-8 px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] items-center gap-1.5 cursor-pointer shrink-0 whitespace-nowrap"
            @click="emit('open-director')"
          >
            <Compass class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('directorSteer') }}</span>
          </button>
          <PartyCommandPopover v-if="!combatActive && aiTeammates?.length" class="shrink-0" :teammates="aiTeammates" :game-language="gameLanguage" :disabled="inputDisabled" @add="draft = [draft.trim(), $event].filter(Boolean).join('\n')" />
          <PlayComposerToolsMenu
            class="shrink-0" :is-gm="isGm" :extra-actions="extraToolsActions"
            @open-workbench="emit('open-workbench')" @open-payment="emit('open-payment')" @open-ruleset="emit('open-ruleset')"
            @open-director="emit('open-director')" @open-preferences="emit('open-preferences')" @trigger-action="emit('trigger-tool-action', $event)"
          />
        </div>
      </div>

      <!-- Slot for Lane E's Authoritative Combat Action Toolbar -->
      <slot v-if="combatActive" name="combat-toolbar" />

      <!-- Non-blocking First-Turn Newcomer Tip (auto-dismissed permanently on first message) -->
      <div
        v-if="showFirstTurnTip"
        data-testid="first-turn-tip"
        class="rounded-xl border border-[var(--accent-border)]/70 bg-[var(--accent-soft)]/35 px-3 py-1.5 flex items-center justify-between gap-2 text-[11.5px] text-[var(--text-secondary)]"
      >
        <span class="inline-flex items-center gap-1.5 min-w-0">
          <Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
          <span class="truncate">{{ t('firstTurnQuickTip') }}</span>
        </span>
        <button
          type="button"
          class="shrink-0 h-5 w-5 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer"
          :title="t('close')"
          @click="dismissFirstTurnTip"
        >
          <X class="h-3 w-3" />
        </button>
      </div>

      <!-- Single-Row Action Hand Deck / Quick Suggestions -->
      <div
        v-if="!combatActive && showSuggestions && handCards.length"
        class="flex items-center gap-1.5 flex-nowrap overflow-x-auto df-no-scrollbar sm:flex-wrap pb-0.5"
      >
        <button
          v-for="item in handCards"
          :key="item.id"
          type="button"
          :disabled="inputDisabled"
          class="shrink-0 h-7 px-3 rounded-full border text-xs transition-colors inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
          :class="item.tone === 'danger' || item.tone === 'combat'
            ? 'border-[color-mix(in_srgb,var(--danger)_40%,transparent)] bg-[var(--danger-soft)] text-[var(--danger)]'
            : item.tone === 'magic' || item.tone === 'accent'
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)]'"
          @click="useCard(item.text, item.skillKey)"
        >
          <component :is="item.icon" v-if="item.icon" class="h-3 w-3 text-[var(--accent-strong)] shrink-0" />
          <span>{{ item.label }}</span>
          <span v-if="item.meta" class="font-mono text-[10.5px] opacity-80">{{ item.meta }}</span>
        </button>
      </div>

      <!-- Owner Preview / Delegate Seat Banner (P0-11) -->
      <PlayPreviewBanner v-if="isPreview" :delegate="delegate" @toggle-delegate="emit('toggle-delegate')" />

      <!-- Action Recovery Banner (P0-12) -->
      <ActionRecoveryBanner
        v-if="recovery"
        :message="recovery.message"
        :requires-refresh="requiresRefresh"
        @refresh="handleRecoveryRefresh"
        @focus="focusInput"
      />

      <p v-if="voice.error.value" class="text-[11px] text-[var(--danger)] px-1">{{ voice.error.value }}</p>

      <!-- Textarea + Voice Mic + Send Button -->
      <div class="flex items-end gap-2 rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface-2)]/90 p-2 sm:p-2.5 focus-within:border-[var(--accent-strong)] focus-within:ring-2 focus-within:ring-[var(--accent-soft)] transition-all">
        <textarea
          ref="textareaRef"
          v-model="draft"
          rows="2"
          :disabled="inputDisabled"
          :placeholder="combatActive ? t('combatModePlaceholder') : (showFirstTurnTip ? t('firstTurnActionPlaceholder') : t('actionInputPlaceholder'))"
          class="flex-1 min-w-0 min-h-[44px] bg-transparent px-1.5 py-1 text-[16px] sm:text-[13.5px] leading-snug text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none resize-none max-h-36 disabled:opacity-60"
          @keydown="onKeydown"
        />
        <button
          type="button"
          :disabled="inputDisabled && !voice.recording.value"
          :title="voice.recording.value ? t('voiceInputStop') : t('voiceInputStart')"
          :aria-label="voice.recording.value ? t('voiceInputStop') : t('voiceInputStart')"
          class="h-10 px-2.5 rounded-xl border transition-colors inline-flex items-center gap-1 text-xs cursor-pointer shrink-0 disabled:opacity-50"
          :class="voice.recording.value
            ? 'border-[var(--danger)] bg-[var(--danger-soft)] text-[var(--danger)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)]'"
          @click="voice.toggle()"
        >
          <MicOff v-if="voice.recording.value" class="h-4 w-4" />
          <Mic v-else class="h-4 w-4" />
          <span v-if="voice.recording.value" class="font-mono tabular-nums">{{ voice.seconds.value }}s</span>
          <span v-else-if="voice.transcribing.value">{{ t('voiceTranscribing') }}</span>
        </button>
        <DfButton
          variant="primary"
          size="md"
          class="shrink-0"
          :title="combatActive ? t('send') : t('actAction')"
          :aria-label="combatActive ? t('send') : t('actAction')"
          :loading="isBusy"
          :disabled="!draft.trim() || inputDisabled"
          @click="send"
        >
          <Send class="h-4 w-4" />
          <span class="hidden sm:inline">{{ combatActive ? t('send') : t('actAction') }}</span>
        </DfButton>
      </div>
    </div>
  </div>
</template>
