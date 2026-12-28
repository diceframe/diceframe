<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTabs, { type DfTabItem } from '@/components/ui/DfTabs.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { gamesApi, type KpNegotiationStance } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { renderMarkdown } from '@/lib/markdown'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  open: boolean
  gameKey: string
  gmTitle?: string
  activeUserId?: string
  roundNumber?: number
  readonly?: boolean
}>(), { gmTitle: 'GM', readonly: false })

const emit = defineEmits<{
  'update:open': [value: boolean]
  shared: []
}>()

const { t } = useAppLocale()
const hostTitle = computed(() => props.gmTitle.trim() || 'GM')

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

const mode = ref<string>('ask')
const modeItems = computed<DfTabItem[]>(() => [
  { id: 'ask', label: t('kpTabAsk') },
  { id: 'negotiate', label: t('kpTabNegotiate') },
])

const question = ref('')
const answer = ref('')
const errorText = ref('')
const busy = ref(false)
const shareWithParty = ref(false)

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

const appealQuotaExhausted = computed(() => banterLog.value.length === 0 && appealsUsed.value >= maxAppeals.value)
const negotiationClosed = computed(() =>
  adoptedRound.value !== null
  || turnNumber.value >= MAX_TURNS
  || latestStance.value === 'ruling_stands'
  || latestStance.value === 'clarified'
  || appealQuotaExhausted.value,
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

function stanceClass(stance?: KpNegotiationStance): string {
  if (stance === 'clarified') return 'text-[var(--success)] border-[var(--success)]/45'
  if (stance === 'rule_path') return 'text-[var(--warning)] border-[var(--warning)]/45'
  if (stance === 'ruling_stands') return 'text-[var(--danger)] border-[var(--danger)]/45'
  return 'text-[var(--text-secondary)] border-[var(--border-subtle)]'
}

function resetForGame() {
  question.value = ''
  answer.value = ''
  errorText.value = ''
  shareWithParty.value = false
  banterLog.value = []
  selectedTopic.value = ''
  pitchInput.value = ''
  turnNumber.value = 0
  appealsUsed.value = 0
  maxAppeals.value = DEFAULT_MAX_APPEALS
  isMultiplayer.value = false
  negotiateError.value = ''
  adoptedRound.value = null
}

watch(() => props.gameKey, resetForGame)
watch(() => props.roundNumber, (next, prev) => {
  if (prev !== undefined && next !== undefined && next !== prev) {
    appealsUsed.value = 0
    if (adoptedRound.value !== null && next > adoptedRound.value) {
      adoptedRound.value = null
    }
  }
})

function onPrimaryKey(e: KeyboardEvent, submit: () => void) {
  if (!(e.ctrlKey || e.metaKey) || e.key !== 'Enter' || e.isComposing) return
  e.preventDefault()
  submit()
}

async function submitAsk() {
  const text = question.value.trim()
  if (!text || busy.value || props.readonly) return
  busy.value = true
  answer.value = ''
  errorText.value = ''
  try {
    const response = await gamesApi.askGm(props.gameKey, text, {
      userId: props.activeUserId,
      visibility: shareWithParty.value ? 'party' : 'private',
    })
    answer.value = String(response.answer || response.reply || response.text || '')
    if (response.visibility === 'party') emit('shared')
  } catch (cause) {
    errorText.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function submitNegotiate() {
  const text = pitchInput.value.trim()
  if (!text || negotiating.value || negotiationClosed.value || props.readonly) return
  negotiating.value = true
  negotiateError.value = ''
  const priorHistory = banterLog.value.map(entry => ({ role: entry.role, text: entry.text }))
  try {
    const response = await gamesApi.negotiateGm(props.gameKey, {
      message: text,
      history: priorHistory,
      topic: selectedTopic.value,
    })
    banterLog.value.push({ role: 'player', text })
    banterLog.value.push({
      role: 'gm',
      text: String(response.reply || ''),
      stance: response.stance as KpNegotiationStance | undefined,
      rulingMemo: String(response.ruling_memo || ''),
      condition: String(response.condition || ''),
    })
    turnNumber.value = Number(response.turn_number || 0)
    if (typeof response.appeals_used === 'number') appealsUsed.value = response.appeals_used
    if (typeof response.max_appeals === 'number' && response.max_appeals > 0) maxAppeals.value = response.max_appeals
    if (typeof response.is_multiplayer === 'boolean') isMultiplayer.value = response.is_multiplayer
    if (response.visibility === 'party') emit('shared')
    pitchInput.value = ''
  } catch (cause) {
    negotiateError.value = errorMessage(cause)
  } finally {
    negotiating.value = false
  }
}

async function adoptLatestRuling() {
  const offer = latestOffer.value
  if (!offer?.rulingMemo || adopting.value || adoptedRound.value !== null || props.readonly) return
  adopting.value = true
  negotiateError.value = ''
  const firstPitch = banterLog.value.find(entry => entry.role === 'player')?.text || offer.rulingMemo
  try {
    const res = await gamesApi.adoptNegotiation(props.gameKey, {
      ruling_memo: offer.rulingMemo,
      condition: offer.condition || '',
      summary: firstPitch.slice(0, 140),
    })
    if (res.ok) {
      adoptedRound.value = Number(res.target_round || 0)
      emit('shared')
    }
  } catch (cause) {
    negotiateError.value = errorMessage(cause)
  } finally {
    adopting.value = false
  }
}

function resetNegotiation() {
  banterLog.value = []
  turnNumber.value = 0
  pitchInput.value = ''
  negotiateError.value = ''
  adoptedRound.value = null
}
</script>

<template>
  <DfModal :open="open" :title="t('kpQuestionTitle', { gm: hostTitle })" width="max-w-2xl" @close="emit('update:open', false)">
    <div class="space-y-3 text-xs">
      <DfTabs v-model="mode" :items="modeItems" class="grid w-full grid-cols-2" />

      <!-- MODE 1: Read-only ask -->
      <template v-if="mode === 'ask'">
        <p class="rounded-xl border border-[var(--accent-border)]/60 bg-[var(--accent-soft)]/35 p-3 text-[var(--text-secondary)] leading-relaxed">
          {{ t('kpQuestionBoundary', { gm: hostTitle }) }}
        </p>
        <DfField for-id="kp-question-input" :label="t('kpQuestionLabel')">
          <template #default="{ id }">
            <DfTextarea
              :id="id"
              v-model="question"
              :rows="4"
              maxlength="1000"
              :disabled="busy || readonly"
              :placeholder="t('kpQuestionPlaceholder')"
              class="rounded-xl p-3 text-[13px] resize-y"
              @keydown="onPrimaryKey($event, submitAsk)"
            />
          </template>
        </DfField>
        <label class="flex items-start justify-between gap-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3" :class="busy ? '' : 'cursor-pointer'">
          <span class="space-y-0.5">
            <strong class="block text-[var(--text-primary)]">{{ t('kpQuestionShare') }}</strong>
            <small class="block text-[11px] text-[var(--text-muted)] leading-relaxed">
              {{ shareWithParty ? t('kpQuestionPartyBoundary', { gm: hostTitle }) : t('kpQuestionPrivateBoundary') }}
            </small>
          </span>
          <DfSwitch
            :model-value="shareWithParty"
            :disabled="busy || readonly"
            :label="t('kpQuestionShare')"
            class="mt-0.5"
            @update:model-value="shareWithParty = $event"
          />
        </label>
        <div v-if="answer" class="rounded-xl border-l-2 border-[var(--accent)] bg-[var(--accent-soft)]/30 p-3.5 space-y-1.5" aria-live="polite">
          <strong class="block text-[var(--text-primary)]">{{ t('kpQuestionAnswer', { gm: hostTitle }) }}</strong>
          <div class="df-prose text-[13px] leading-relaxed" v-html="renderMarkdown(answer)" />
        </div>
        <p v-if="errorText" class="text-[var(--danger)]" role="alert">{{ errorText }}</p>
      </template>

      <!-- MODE 2: Bounded ruling appeal + one-shot ruling memo -->
      <template v-else>
        <p class="rounded-xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)]/45 p-3 text-[var(--text-secondary)] leading-relaxed">
          {{ t('kpNegotiateBoundary', { gm: hostTitle, max: MAX_TURNS, maxAppeals }) }}
        </p>

        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="px-2.5 py-0.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] font-semibold text-[var(--text-secondary)]">
            {{ t('kpNegotiateAppealQuota', { used: appealsUsed, max: maxAppeals }) }}
          </span>
          <span v-if="isMultiplayer" class="px-2.5 py-0.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-soft)]/40 text-[11px] font-semibold text-[var(--accent-strong)]">
            {{ t('kpNegotiatePartyVisibleHint') }}
          </span>
        </div>

        <div class="space-y-1.5">
          <span class="font-semibold text-[var(--text-secondary)]">{{ t('kpNegotiateTopicLabel') }}</span>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="tc in topicChoices"
              :key="tc.id"
              type="button"
              class="h-7 px-3 rounded-full border text-[11.5px] font-semibold transition-colors cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed"
              :class="selectedTopic === tc.id
                ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:border-[var(--accent-border)]'"
              :disabled="negotiating || banterLog.length > 0"
              @click="selectedTopic = selectedTopic === tc.id ? '' : tc.id"
            >
              {{ t(tc.labelKey) }}
            </button>
          </div>
        </div>

        <div v-if="banterLog.length > 0" class="space-y-2 max-h-60 overflow-y-auto pr-0.5" aria-live="polite">
          <div
            v-for="(entry, idx) in banterLog"
            :key="idx"
            class="rounded-xl border p-2.5 space-y-1"
            :class="entry.role === 'gm'
              ? 'border-[var(--border-subtle)] border-l-2 border-l-[var(--accent)] bg-[var(--accent-soft)]/20'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]'"
          >
            <div class="flex items-center justify-between gap-2">
              <strong class="text-[var(--text-primary)]">{{ entry.role === 'player' ? t('kpNegotiatePlayerLabel') : hostTitle }}</strong>
              <span
                v-if="entry.role === 'gm' && entry.stance"
                class="px-1.5 py-0.5 rounded-full border bg-[var(--bg-surface-1)] text-[10.5px] font-semibold"
                :class="stanceClass(entry.stance)"
              >
                {{ stanceLabel(entry.stance) }}
              </span>
            </div>
            <p class="whitespace-pre-wrap text-[13px] leading-relaxed text-[var(--text-primary)]">{{ entry.text }}</p>
          </div>
        </div>

        <div
          v-if="latestOffer"
          class="rounded-xl border border-[var(--accent-border)]/60 bg-[var(--accent-soft)]/25 p-3 space-y-1.5"
        >
          <div class="flex items-center justify-between gap-2">
            <strong class="text-[var(--text-primary)]">{{ t('kpNegotiateRulingTitle') }}</strong>
            <span class="px-1.5 py-0.5 rounded-full border bg-[var(--bg-surface-1)] text-[10.5px] font-semibold" :class="stanceClass(latestOffer.stance)">
              {{ stanceLabel(latestOffer.stance) }}
            </span>
          </div>
          <p class="text-[13px] leading-relaxed text-[var(--text-primary)]">{{ latestOffer.rulingMemo }}</p>
          <p v-if="latestOffer.condition" class="text-[11.5px] text-[var(--text-secondary)]">
            <strong>{{ t('kpNegotiateConditionLabel') }}:</strong> {{ latestOffer.condition }}
          </p>
          <div class="flex justify-end pt-0.5">
            <span v-if="adoptedRound !== null" class="text-[11.5px] font-semibold text-[var(--success)]">
              {{ t('kpNegotiateAdoptedBadge', { round: adoptedRound }) }}
            </span>
            <DfButton v-else size="xs" variant="primary" :loading="adopting" :disabled="readonly" @click="adoptLatestRuling">
              {{ adopting ? t('kpNegotiateAdopting') : t('kpNegotiateAdoptBtn') }}
            </DfButton>
          </div>
        </div>

        <DfField
          v-if="!negotiationClosed"
          for-id="kp-negotiate-input"
          :label="t('kpNegotiateInputLabel', { gm: hostTitle })"
          :hint="t('kpNegotiateTurnCounter', { turn: turnNumber + 1, max: MAX_TURNS })"
        >
          <template #default="{ id, hintId }">
            <DfTextarea
              :id="id"
              v-model="pitchInput"
              :rows="3"
              maxlength="1000"
              :disabled="negotiating || readonly"
              :placeholder="t('kpNegotiatePlaceholder')"
              :aria-describedby="hintId"
              class="rounded-xl p-3 text-[13px] resize-y"
              @keydown="onPrimaryKey($event, submitNegotiate)"
            />
          </template>
        </DfField>

        <p v-if="negotiateError" class="text-[var(--danger)]" role="alert">{{ negotiateError }}</p>
      </template>
    </div>

    <template #footer>
      <DfButton variant="ghost" :disabled="busy || negotiating || adopting" @click="emit('update:open', false)">{{ t('close') }}</DfButton>
      <template v-if="mode === 'ask'">
        <DfButton variant="primary" :loading="busy" :disabled="readonly || !question.trim()" @click="submitAsk">
          {{ busy ? t('kpQuestionAsking', { gm: hostTitle }) : t('kpQuestionSubmit') }}
        </DfButton>
      </template>
      <template v-else>
        <DfButton
          v-if="banterLog.length > 0"
          variant="outline"
          :disabled="readonly || negotiating || adopting || appealsUsed >= maxAppeals"
          @click="resetNegotiation"
        >
          {{ t('kpNegotiateReset') }}
        </DfButton>
        <DfButton
          v-if="!negotiationClosed"
          variant="primary"
          :loading="negotiating"
          :disabled="readonly || !pitchInput.trim()"
          @click="submitNegotiate"
        >
          {{ negotiating ? t('kpNegotiateSending', { gm: hostTitle }) : t('kpNegotiateSend') }}
        </DfButton>
      </template>
    </template>
  </DfModal>
</template>
