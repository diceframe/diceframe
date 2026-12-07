<script setup lang="ts">
import { computed, ref } from 'vue'
import { api } from '@/api/client'
import type {
  KpAdoptRulingResponse,
  KpNegotiateResponse,
  KpNegotiationStance,
  KpQuestionResponse,
} from '@/api/types'
import { useLocale } from '@/composables/useLocale'
import Modal from '@/components/ui/Modal.vue'

const props = withDefaults(defineProps<{ gameKey: string; gmTitle?: string }>(), { gmTitle: 'GM' })
const emit = defineEmits<{ close: []; shared: [] }>()
const { t } = useLocale()
const hostTitle = computed(() => props.gmTitle.trim() || 'GM')

type DialogMode = 'ask' | 'negotiate'
type NegotiationTopic = '' | 'explain_ruling' | 'alternate_skill' | 'clarify_fact' | 'rule_resource'

interface BanterEntry {
  role: 'player' | 'gm'
  text: string
  stance?: KpNegotiationStance
  rulingMemo?: string
  condition?: string
}

const MAX_TURNS = 3
const DEFAULT_MAX_APPEALS = 2

const mode = ref<DialogMode>('ask')

// Mode 1: Read-only Ask
const question = ref('')
const answer = ref('')
const error = ref('')
const busy = ref(false)
const shareWithParty = ref(false)

// Mode 2: Bounded Ruling Appeal + One-Shot Ruling Memo
const selectedTopic = ref<NegotiationTopic>('')
const pitchInput = ref('')
const banterLog = ref<BanterEntry[]>([])
const turnNumber = ref(0)
const appealsUsed = ref(0)
const maxAppeals = ref(DEFAULT_MAX_APPEALS)
const isMultiplayer = ref(false)
const negotiating = ref(false)
const negotiateError = ref('')
const adopting = ref(false)
const adoptedRound = ref<number | null>(null)

const latestOffer = computed(() => {
  for (let i = banterLog.value.length - 1; i >= 0; i -= 1) {
    const item = banterLog.value[i]
    if (item.role === 'gm' && item.rulingMemo && (item.stance === 'rule_path' || item.stance === 'clarified')) {
      return item
    }
  }
  return null
})

const latestStance = computed<KpNegotiationStance | ''>(() => {
  for (let i = banterLog.value.length - 1; i >= 0; i -= 1) {
    const item = banterLog.value[i]
    if (item.role === 'gm' && item.stance) return item.stance
  }
  return ''
})

const appealQuotaExhausted = computed(
  () => banterLog.value.length === 0 && appealsUsed.value >= maxAppeals.value,
)

const negotiationClosed = computed(
  () =>
    adoptedRound.value !== null ||
    turnNumber.value >= MAX_TURNS ||
    latestStance.value === 'ruling_stands' ||
    latestStance.value === 'clarified' ||
    appealQuotaExhausted.value,
)

const topicChoices = [
  { id: 'explain_ruling', labelKey: 'kpNegotiateTopicExplainRuling' },
  { id: 'alternate_skill', labelKey: 'kpNegotiateTopicAlternateSkill' },
  { id: 'clarify_fact', labelKey: 'kpNegotiateTopicClarifyFact' },
  { id: 'rule_resource', labelKey: 'kpNegotiateTopicRuleResource' },
] as const

function stanceLabel(stance?: KpNegotiationStance): string {
  if (stance === 'rule_path') return t('kpNegotiateStanceRulePath')
  if (stance === 'clarified') return t('kpNegotiateStanceClarified')
  if (stance === 'ruling_stands') return t('kpNegotiateStanceRulingStands')
  return t('kpNegotiateStanceOpen')
}

async function submitAsk(): Promise<void> {
  const text = question.value.trim()
  if (!text || busy.value) return
  busy.value = true
  answer.value = ''
  error.value = ''
  try {
    const response = await api<KpQuestionResponse>(
      `/games/${encodeURIComponent(props.gameKey)}/kp-question`,
      {
        method: 'POST',
        body: JSON.stringify({
          question: text,
          visibility: shareWithParty.value ? 'party' : 'private',
        }),
      },
    )
    answer.value = response.answer
    if (response.visibility === 'party') emit('shared')
  } catch (cause: unknown) {
    error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    busy.value = false
  }
}

async function submitNegotiate(): Promise<void> {
  const text = pitchInput.value.trim()
  if (!text || negotiating.value || negotiationClosed.value) return
  negotiating.value = true
  negotiateError.value = ''
  const priorHistory = banterLog.value.map((entry) => ({
    role: entry.role,
    text: entry.text,
  }))
  try {
    const response = await api<KpNegotiateResponse>(
      `/games/${encodeURIComponent(props.gameKey)}/kp-negotiate`,
      {
        method: 'POST',
        body: JSON.stringify({
          message: text,
          history: priorHistory,
          topic: selectedTopic.value,
        }),
      },
    )
    banterLog.value.push({ role: 'player', text })
    banterLog.value.push({
      role: 'gm',
      text: response.reply,
      stance: response.stance,
      rulingMemo: response.ruling_memo,
      condition: response.condition,
    })
    turnNumber.value = response.turn_number
    if (typeof response.appeals_used === 'number') appealsUsed.value = response.appeals_used
    if (typeof response.max_appeals === 'number' && response.max_appeals > 0) {
      maxAppeals.value = response.max_appeals
    }
    if (typeof response.is_multiplayer === 'boolean') {
      isMultiplayer.value = response.is_multiplayer
    }
    if (response.visibility === 'party') {
      emit('shared')
    }
    pitchInput.value = ''
  } catch (cause: unknown) {
    negotiateError.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    negotiating.value = false
  }
}

async function adoptLatestRuling(): Promise<void> {
  const offer = latestOffer.value
  if (!offer?.rulingMemo || adopting.value || adoptedRound.value !== null) return
  adopting.value = true
  negotiateError.value = ''
  const firstPlayerPitch = banterLog.value.find((e) => e.role === 'player')?.text || offer.rulingMemo
  try {
    const res = await api<KpAdoptRulingResponse>(
      `/games/${encodeURIComponent(props.gameKey)}/kp-negotiate/adopt`,
      {
        method: 'POST',
        body: JSON.stringify({
          ruling_memo: offer.rulingMemo,
          condition: offer.condition || '',
          summary: firstPlayerPitch.slice(0, 140),
        }),
      },
    )
    if (res.ok) {
      adoptedRound.value = res.target_round
      emit('shared')
    }
  } catch (cause: unknown) {
    negotiateError.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    adopting.value = false
  }
}

function resetNegotiation(): void {
  banterLog.value = []
  turnNumber.value = 0
  pitchInput.value = ''
  negotiateError.value = ''
  adoptedRound.value = null
}
</script>

<template>
  <Modal :title="t('kpQuestionTitle', { gm: hostTitle })" dialog-class="kp-question-dialog" @close="emit('close')">
    <div class="kp-mode-tabs" role="tablist">
      <button
        type="button"
        role="tab"
        class="kp-mode-tab"
        :class="{ active: mode === 'ask' }"
        :aria-selected="mode === 'ask'"
        @click="mode = 'ask'"
      >
        {{ t('kpTabAsk') }}
      </button>
      <button
        type="button"
        role="tab"
        class="kp-mode-tab"
        :class="{ active: mode === 'negotiate' }"
        :aria-selected="mode === 'negotiate'"
        @click="mode = 'negotiate'"
      >
        {{ t('kpTabNegotiate') }}
      </button>
    </div>

    <!-- MODE 1: Original Pure Read-Only Ask -->
    <template v-if="mode === 'ask'">
      <p class="kp-question-boundary">{{ t('kpQuestionBoundary', { gm: hostTitle }) }}</p>
      <label class="kp-question-field">
        <span>{{ t('kpQuestionLabel') }}</span>
        <textarea
          v-model="question"
          maxlength="1000"
          :disabled="busy"
          :placeholder="t('kpQuestionPlaceholder')"
          autofocus
          @keydown.ctrl.enter.prevent="submitAsk"
        />
      </label>
      <label class="kp-question-visibility">
        <input v-model="shareWithParty" type="checkbox" :disabled="busy" />
        <span>
          <strong>{{ t('kpQuestionShare') }}</strong>
          <small>{{ shareWithParty ? t('kpQuestionPartyBoundary', { gm: hostTitle }) : t('kpQuestionPrivateBoundary') }}</small>
        </span>
      </label>
      <div v-if="answer" class="kp-question-answer" aria-live="polite">
        <strong>{{ t('kpQuestionAnswer', { gm: hostTitle }) }}</strong>
        <p>{{ answer }}</p>
      </div>
      <p v-if="error" class="kp-question-error" role="alert">{{ error }}</p>
    </template>

    <!-- MODE 2: Bounded Ruling Appeal + One-Shot Ruling Memo -->
    <template v-else>
      <p class="kp-question-boundary kp-negotiate-boundary">
        {{ t('kpNegotiateBoundary', { gm: hostTitle, max: MAX_TURNS, maxAppeals }) }}
      </p>

      <div class="kp-appeal-meta">
        <span class="kp-quota-pill">
          {{ t('kpNegotiateAppealQuota', { used: appealsUsed, max: maxAppeals }) }}
        </span>
        <span v-if="isMultiplayer" class="kp-party-pill">
          {{ t('kpNegotiatePartyVisibleHint') }}
        </span>
      </div>

      <div class="kp-topic-bar">
        <span class="kp-topic-label">{{ t('kpNegotiateTopicLabel') }}</span>
        <div class="kp-topic-chips">
          <button
            v-for="tc in topicChoices"
            :key="tc.id"
            type="button"
            class="kp-topic-chip"
            :class="{ active: selectedTopic === tc.id }"
            :disabled="negotiating || banterLog.length > 0"
            @click="selectedTopic = selectedTopic === tc.id ? '' : tc.id"
          >
            {{ t(tc.labelKey) }}
          </button>
        </div>
      </div>

      <div v-if="banterLog.length > 0" class="kp-banter-log" aria-live="polite">
        <div
          v-for="(entry, idx) in banterLog"
          :key="idx"
          class="kp-banter-bubble"
          :class="entry.role"
        >
          <div class="kp-banter-head">
            <strong>{{ entry.role === 'player' ? t('kpNegotiatePlayerLabel') : hostTitle }}</strong>
            <span v-if="entry.role === 'gm' && entry.stance" class="kp-stance-badge" :class="entry.stance">
              {{ stanceLabel(entry.stance) }}
            </span>
          </div>
          <p>{{ entry.text }}</p>
        </div>
      </div>

      <!-- Adoptable One-Shot Ruling Memo Card -->
      <div v-if="latestOffer" class="kp-ruling-card">
        <div class="kp-ruling-head">
          <strong>{{ t('kpNegotiateRulingTitle') }}</strong>
          <span class="kp-stance-badge" :class="latestOffer.stance">{{ stanceLabel(latestOffer.stance) }}</span>
        </div>
        <p class="kp-ruling-text">{{ latestOffer.rulingMemo }}</p>
        <p v-if="latestOffer.condition" class="kp-ruling-condition">
          <strong>{{ t('kpNegotiateConditionLabel') }}:</strong> {{ latestOffer.condition }}
        </p>
        <div class="kp-ruling-footer">
          <span v-if="adoptedRound !== null" class="kp-adopted-badge">
            {{ t('kpNegotiateAdoptedBadge', { round: adoptedRound }) }}
          </span>
          <button
            v-else
            type="button"
            class="primary"
            :disabled="adopting"
            @click="adoptLatestRuling"
          >
            {{ adopting ? t('kpNegotiateAdopting') : t('kpNegotiateAdoptBtn') }}
          </button>
        </div>
      </div>

      <label v-if="!negotiationClosed" class="kp-question-field kp-negotiate-field">
        <span class="kp-negotiate-label-row">
          <span>{{ t('kpNegotiateInputLabel', { gm: hostTitle }) }}</span>
          <small class="kp-turn-pill">{{ t('kpNegotiateTurnCounter', { turn: turnNumber + 1, max: MAX_TURNS }) }}</small>
        </span>
        <textarea
          v-model="pitchInput"
          maxlength="1000"
          :disabled="negotiating"
          :placeholder="t('kpNegotiatePlaceholder')"
          @keydown.ctrl.enter.prevent="submitNegotiate"
        />
      </label>

      <p v-if="negotiateError" class="kp-question-error" role="alert">{{ negotiateError }}</p>
    </template>

    <template #actions>
      <button type="button" :disabled="busy || negotiating || adopting" @click="emit('close')">
        {{ t('close') }}
      </button>
      <template v-if="mode === 'ask'">
        <button type="button" class="primary" :disabled="busy || !question.trim()" @click="submitAsk">
          {{ busy ? t('kpQuestionAsking', { gm: hostTitle }) : t('kpQuestionSubmit') }}
        </button>
      </template>
      <template v-else>
        <button
          v-if="banterLog.length > 0"
          type="button"
          :disabled="negotiating || adopting || appealsUsed >= maxAppeals"
          @click="resetNegotiation"
        >
          {{ t('kpNegotiateReset') }}
        </button>
        <button
          v-if="!negotiationClosed"
          type="button"
          class="primary"
          :disabled="negotiating || !pitchInput.trim()"
          @click="submitNegotiate"
        >
          {{ negotiating ? t('kpNegotiateSending', { gm: hostTitle }) : t('kpNegotiateSend') }}
        </button>
      </template>
    </template>
  </Modal>
</template>

<style scoped>
.kp-mode-tabs {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  padding: 4px;
  margin-bottom: 12px;
  border-radius: var(--df-radius-md);
  background: var(--df-surface-raised);
  border: 1px solid var(--df-border-soft);
}

.kp-mode-tab {
  border: 1px solid transparent;
  background: transparent;
  color: var(--df-text-secondary);
  font-size: 13px;
  font-weight: 700;
  padding: 7px 10px;
  border-radius: calc(var(--df-radius-md) - 2px);
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease, border-color 0.15s ease;
}

.kp-mode-tab.active {
  background: color-mix(in srgb, var(--df-interactive) 16%, var(--df-surface-1));
  border-color: color-mix(in srgb, var(--df-interactive) 45%, var(--df-border-soft));
  color: var(--df-text);
}

.kp-question-boundary {
  margin: 0 0 12px;
  padding: 9px 11px;
  border: 1px solid color-mix(in srgb, var(--df-interactive) 30%, var(--df-border-soft));
  border-radius: var(--df-radius-md);
  color: var(--df-text-secondary);
  background: color-mix(in srgb, var(--df-interactive) 7%, var(--df-surface-1));
  font-size: 12.5px;
  line-height: 1.55;
}

.kp-negotiate-boundary {
  border-color: color-mix(in srgb, var(--df-accent, #d4a656) 38%, var(--df-border-soft));
  background: color-mix(in srgb, var(--df-accent, #d4a656) 8%, var(--df-surface-1));
}

.kp-topic-bar {
  display: grid;
  gap: 6px;
  margin-bottom: 12px;
}

.kp-topic-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--df-text-secondary);
}

.kp-topic-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.kp-topic-chip {
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--df-border-soft);
  background: var(--df-surface-raised);
  color: var(--df-text-secondary);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.kp-topic-chip.active {
  border-color: var(--df-interactive);
  background: color-mix(in srgb, var(--df-interactive) 16%, var(--df-surface-1));
  color: var(--df-text);
}

.kp-banter-log {
  display: grid;
  gap: 8px;
  max-height: 240px;
  overflow-y: auto;
  margin-bottom: 12px;
  padding-right: 2px;
}

.kp-banter-bubble {
  padding: 9px 12px;
  border-radius: var(--df-radius-md);
  border: 1px solid var(--df-border-soft);
  background: var(--df-surface-raised);
}

.kp-banter-bubble.gm {
  border-left: 3px solid var(--df-interactive);
  background: color-mix(in srgb, var(--df-interactive) 8%, var(--df-surface-raised));
}

.kp-banter-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
  font-size: 12.5px;
}

.kp-banter-bubble p {
  margin: 0;
  color: var(--df-text);
  font-size: 13px;
  line-height: 1.65;
  white-space: pre-wrap;
}

.kp-appeal-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

.kp-quota-pill,
.kp-party-pill {
  font-size: 11.5px;
  font-weight: 600;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--df-border-soft);
  background: var(--df-surface-raised);
  color: var(--df-text-secondary);
}

.kp-party-pill {
  border-color: color-mix(in srgb, var(--df-interactive) 35%, var(--df-border-soft));
  color: var(--df-interactive);
}

.kp-stance-badge {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--df-surface-1);
  color: var(--df-text-secondary);
  border: 1px solid var(--df-border-soft);
}

.kp-stance-badge.clarified {
  color: #16a34a;
  border-color: rgba(22, 163, 74, 0.45);
}

.kp-stance-badge.rule_path {
  color: #d97706;
  border-color: rgba(217, 119, 6, 0.45);
}

.kp-stance-badge.ruling_stands {
  color: var(--df-danger-strong);
  border-color: color-mix(in srgb, var(--df-danger-strong) 45%, transparent);
}

.kp-ruling-card {
  margin-bottom: 12px;
  padding: 11px 13px;
  border-radius: var(--df-radius-md);
  border: 1px solid color-mix(in srgb, var(--df-accent, #d4a656) 45%, var(--df-border-soft));
  background: color-mix(in srgb, var(--df-accent, #d4a656) 10%, var(--df-surface-raised));
  display: grid;
  gap: 6px;
}

.kp-ruling-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12.5px;
}

.kp-ruling-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--df-text);
}

.kp-ruling-condition {
  margin: 0;
  font-size: 12px;
  color: var(--df-text-secondary);
}

.kp-ruling-footer {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  margin-top: 2px;
}

.kp-adopted-badge {
  font-size: 12px;
  font-weight: 700;
  color: #16a34a;
}

.kp-question-field {
  display: grid;
  gap: 7px;
}

.kp-negotiate-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.kp-turn-pill {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--df-text-secondary);
}

.kp-question-visibility {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-top: 12px;
  padding: 10px 11px;
  border-radius: var(--df-radius-md);
  background: var(--df-surface-raised);
  cursor: pointer;
}

.kp-question-visibility input { margin-top: 3px; }
.kp-question-visibility span { display: grid; gap: 2px; }
.kp-question-visibility small { color: var(--df-text-secondary); line-height: 1.5; }

.kp-question-field > span,
.kp-question-answer > strong {
  color: var(--df-text);
  font-weight: 700;
}

.kp-question-field textarea {
  min-height: 92px;
  max-height: 220px;
  resize: vertical;
}

.kp-question-answer {
  margin-top: 14px;
  padding: 12px 14px;
  border-left: 3px solid var(--df-interactive);
  border-radius: var(--df-radius-md);
  background: color-mix(in srgb, var(--df-interactive) 9%, var(--df-surface-raised));
}

.kp-question-answer p {
  margin: 7px 0 0;
  color: var(--df-text);
  line-height: 1.7;
  white-space: pre-wrap;
}

.kp-question-error {
  margin: 10px 0 0;
  color: var(--df-danger-strong);
}
</style>
