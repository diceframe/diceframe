<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Coins, Compass, Dices, HeartPulse, Image as ImageIcon, RefreshCw, ScrollText, Sliders } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { errorMessage } from '@/api/client'
import { downloadResponse } from '@/lib/browser'
import type { GameDetail, PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { playDeepApi, rulesetsApi, type JsonRecord } from '@/features/rulesets/api'
import { economyProposalActions, isPayerConfirmedProposal } from '@/pages/play/playActionPermissions'
import AdventureWorkbenchTab from './AdventureWorkbenchTab.vue'
import MediaWorkbenchTab from './MediaWorkbenchTab.vue'
import CheckModesTab from './CheckModesTab.vue'
import PlayPaymentHistory from './PlayPaymentHistory.vue'
import RecoveryTab from './RecoveryTab.vue'
import RoomTravelWorkbenchTab from './RoomTravelWorkbenchTab.vue'
import RunStoryWorkbenchTab from './RunStoryWorkbenchTab.vue'

const props = withDefaults(defineProps<{
  open: boolean
  gameKey: string
  game: GameDetail | null
  players: PlayerSeat[]
  activeUserId: string
  isGm?: boolean
  initialTab?: 'economy' | 'adventure' | 'runStory' | 'recovery' | 'checkModes' | 'media' | 'room'
}>(), { isGm: false })

const emit = defineEmits<{
  'update:open': [value: boolean]
  refresh: []
  'open-storyboard': []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const activeTab = ref<'economy' | 'adventure' | 'runStory' | 'recovery' | 'checkModes' | 'media' | 'room'>('economy')
const loading = ref(false)
const busy = ref(false)

const payPayerUid = ref('')
const payRecipientUid = ref('')
const payReason = ref('')
const payAmount = ref(10)

const adventureData = ref<JsonRecord | null>(null)
const runStoryData = ref<JsonRecord | null>(null)
const recoveryData = ref<JsonRecord | null>(null)
const checkModesData = ref<JsonRecord | null>(null)
const recoverySupported = ref(false)
const checkModesSupported = ref(false)
const speakersData = ref<JsonRecord | null>(null)
const storyboardData = ref<JsonRecord | null>(null)
const healthData = ref<JsonRecord | null>(null)
const travelData = ref<JsonRecord | null>(null)

const rawGame = computed(() => (props.game || {}) as unknown as JsonRecord)
const gmUid = computed(() => String(rawGame.value.gm_uid || ''))

function paymentActions(pay: JsonRecord) {
  return economyProposalActions(pay, String(props.activeUserId || ''), gmUid.value)
}

function gmCannotConfirm(pay: JsonRecord): boolean {
  const actions = paymentActions(pay)
  return isPayerConfirmedProposal(pay) && actions.reject && !actions.approve
}

const pendingPayments = computed<JsonRecord[]>(() => {
  const list = rawGame.value.economy_proposals || rawGame.value.pending_payments || rawGame.value.payments
  return Array.isArray(list) ? (list as JsonRecord[]) : []
})

const playerOptions = computed(() =>
  props.players.map(p => ({ value: p.user_id, label: String(p.character_name || p.name || p.user_id) })),
)

const visibleTabs = computed(() => {
  const all = [
    { id: 'economy' as const, label: t('playDeepTabEconomy'), icon: Coins, gmOnly: false },
    { id: 'adventure' as const, label: t('playDeepTabAdventure'), icon: Compass, gmOnly: false },
    { id: 'runStory' as const, label: t('playDeepTabRunStory'), icon: ScrollText, gmOnly: true },
    ...(recoverySupported.value
      ? [{ id: 'recovery' as const, label: t('playDeepTabRecovery'), icon: HeartPulse, gmOnly: false }]
      : []),
    ...(checkModesSupported.value
      ? [{ id: 'checkModes' as const, label: t('playDeepTabCheckModes'), icon: Dices, gmOnly: false }]
      : []),
    { id: 'media' as const, label: t('playDeepTabMedia'), icon: ImageIcon, gmOnly: true },
    { id: 'room' as const, label: t('playDeepTabRoom'), icon: Sliders, gmOnly: true },
  ]
  return props.isGm ? all : all.filter(tab => !tab.gmOnly)
})

function runStoryRunId(): string {
  return String(runStoryData.value?.run_id || rawGame.value.run_id || '')
}

function runStoryActionPayload(action: 'advance' | 'carry'): JsonRecord {
  const base: JsonRecord = { run_id: runStoryRunId() }
  if (action === 'carry') {
    const deliveries = Array.isArray(runStoryData.value?.carry_deliveries) ? (runStoryData.value!.carry_deliveries as JsonRecord[]) : []
    const pending = deliveries.find(d => d.status !== 'delivered')
    base.delivery_id = String(pending?.id || `carry_${Date.now().toString(36)}`)
  }
  return base
}

function runStoryAdventureDraftPayload(): JsonRecord {
  const storyObj = (runStoryData.value?.story && typeof runStoryData.value.story === 'object' ? runStoryData.value.story : {}) as JsonRecord
  const slug = props.gameKey.replace(/[^a-zA-Z0-9_-]/g, '_').replace(/^_+|_+$/g, '').slice(0, 32) || 'story'
  return {
    run_id: runStoryRunId(),
    revision: Number(storyObj.revision ?? 0),
    directory_id: `${slug}-${Date.now().toString(36)}`,
  }
}

function recoveryMeta() {
  const data = (recoveryData.value || {}) as JsonRecord
  return {
    run_id: String(data.run_id || rawGame.value.run_id || ''),
    expected_revision: Number(data.revision ?? 0),
    operation_id: `rec_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
  }
}

function checkModePayloadFor(userId: string, mode?: string) {
  const data = (checkModesData.value || {}) as JsonRecord
  const seats = Array.isArray(data.seats) ? (data.seats as JsonRecord[]) : []
  const seat = seats.find(s => String(s.uid || s.user_id) === userId)
  return {
    expected_revision: Number(data.revision ?? 0),
    run_id: String(data.run_id || rawGame.value.run_id || ''),
    context_id: String(seat?.context_id || ''),
    ...(mode ? { mode } : {}),
  }
}

async function loadTab() {
  if (!props.gameKey) return
  loading.value = true
  try {
    if (!payPayerUid.value) payPayerUid.value = props.activeUserId || props.players[0]?.user_id || ''
    if (!payRecipientUid.value) payRecipientUid.value = props.players.find(p => p.user_id !== payPayerUid.value)?.user_id || payPayerUid.value
    if (activeTab.value === 'adventure') {
      adventureData.value = await playDeepApi.adventure(props.gameKey).catch(() => null)
    } else if (activeTab.value === 'runStory') {
      runStoryData.value = await playDeepApi.runStory(props.gameKey).catch(() => null)
    } else if (activeTab.value === 'recovery') {
      recoveryData.value = await playDeepApi.recovery(props.gameKey).catch(() => null)
      if (recoveryData.value) recoverySupported.value = Boolean(recoveryData.value.supported)
    } else if (activeTab.value === 'checkModes') {
      checkModesData.value = await playDeepApi.checkModes(props.gameKey).catch(() => null)
      syncCheckModesSupport()
    } else if (activeTab.value === 'media') {
      const [sp, sb] = await Promise.all([
        playDeepApi.storySpeakers(props.gameKey).catch(() => null),
        playDeepApi.storyboardDraft(props.gameKey).catch(() => null),
      ])
      speakersData.value = sp
      storyboardData.value = sb
    } else if (activeTab.value === 'room') {
      const [hl, tr] = await Promise.all([
        playDeepApi.health(props.gameKey).catch(() => null),
        playDeepApi.travelOptions(props.gameKey).catch(() => null),
      ])
      healthData.value = hl
      travelData.value = tr
    }
  } finally {
    loading.value = false
  }
}

async function runOp(fn: () => Promise<unknown>, successMsg = t('saved')) {
  if (busy.value) return
  busy.value = true
  try {
    await fn()
    toast.success(successMsg)
    await loadTab()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function submitPayment() {
  if (!props.isGm || !payReason.value.trim()) return
  await runOp(() =>
    playDeepApi.createPayment(props.gameKey, {
      payer_uid: payPayerUid.value,
      recipient_uid: payRecipientUid.value || payPayerUid.value,
      source: 'gm_manual',
      amount: Number(payAmount.value) || 0,
      reason: payReason.value.trim(),
    }),
  )
  payReason.value = ''
}

async function exportRunStory() {
  try {
    const res = await playDeepApi.runStoryExport(props.gameKey)
    await downloadResponse(res, `${props.gameKey}-story.md`)
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

function syncCheckModesSupport() {
  const seats = Array.isArray(checkModesData.value?.seats)
    ? (checkModesData.value!.seats as JsonRecord[])
    : []
  checkModesSupported.value = Boolean(
    checkModesData.value && checkModesData.value.ok !== false
    && seats.some(seat => Boolean(seat.kind)),
  )
}

async function loadCapabilities() {
  const [rec, cm] = await Promise.all([
    playDeepApi.recovery(props.gameKey).catch(() => null),
    playDeepApi.checkModes(props.gameKey).catch(() => null),
  ])
  if (rec) recoveryData.value = rec
  if (cm) checkModesData.value = cm
  recoverySupported.value = Boolean(rec && rec.supported)
  syncCheckModesSupport()
}

async function openWorkbench() {
  if (!props.gameKey) return
  await loadCapabilities()
  if (props.initialTab && visibleTabs.value.some(tab => tab.id === props.initialTab)) {
    if (activeTab.value !== props.initialTab) {
      activeTab.value = props.initialTab
      return
    }
  } else if (!visibleTabs.value.some(tab => tab.id === activeTab.value)) {
    activeTab.value = visibleTabs.value[0]?.id || 'economy'
    return
  }
  await loadTab()
}

watch(() => props.open, (isOpen) => {
  if (!isOpen) return
  void openWorkbench()
})
watch(() => props.gameKey, () => {
  recoverySupported.value = false
  checkModesSupported.value = false
  recoveryData.value = null
  checkModesData.value = null
})
watch(activeTab, () => {
  if (props.open) void loadTab()
})
</script>

<template>
  <DfModal :open="open" :title="t('playDeepWorkbench')" size="xl" @update:open="emit('update:open', $event)">
    <div class="space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[var(--border-subtle)]">
        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="tab in visibleTabs"
            :key="tab.id"
            type="button"
            class="inline-flex items-center gap-1.5 h-8 px-2.5 rounded-lg text-xs font-medium cursor-pointer transition-colors"
            :class="activeTab === tab.id ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-border)]' : 'text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)]'"
            @click="activeTab = tab.id"
          >
            <component :is="tab.icon" class="h-3.5 w-3.5" />
            <span>{{ tab.label }}</span>
          </button>
        </div>
        <DfButton size="xs" variant="outline" :loading="loading" :title="t('refresh')" :aria-label="t('refresh')" @click="loadTab">
          <RefreshCw class="h-3.5 w-3.5" />
        </DfButton>
      </div>

      <!-- TAB 1: Economy & Payments -->
      <div v-if="activeTab === 'economy'" class="space-y-4">
        <div v-if="isGm" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
          <div class="text-xs font-semibold text-[var(--text-primary)]">{{ t('paymentCreateTitle') }}</div>
          <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
            <DfSelect v-model="payPayerUid" :options="playerOptions" />
            <DfSelect v-model="payRecipientUid" :options="playerOptions" />
            <input
              v-model.number="payAmount"
              type="number"
              :placeholder="t('paymentAmountPlaceholder')"
              class="h-9 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 text-xs font-mono text-[var(--text-primary)]"
            >
          </div>
          <div class="flex gap-2">
            <input
              v-model="payReason"
              type="text"
              :placeholder="t('paymentReasonPlaceholder')"
              class="flex-1 h-9 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 text-xs text-[var(--text-primary)]"
            >
            <DfButton size="sm" variant="primary" :loading="busy" @click="submitPayment">{{ t('paymentSubmit') }}</DfButton>
          </div>
        </div>

        <div v-if="pendingPayments.length" class="space-y-2">
          <div
            v-for="(pay, idx) in pendingPayments"
            :key="String(pay.id || pay.payment_id || idx)"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-xs"
          >
            <div>
              <strong class="text-[var(--text-primary)]">{{ pay.reason || pay.title || pay.id }}</strong>
              <span class="ml-2 font-mono text-[var(--accent-strong)]">{{ pay.amount }} {{ pay.currency || '' }}</span>
              <p v-if="gmCannotConfirm(pay)" class="mt-1 text-[11px] text-[var(--text-muted)]">{{ t('economyPayerConfirmOnlyHint') }}</p>
            </div>
            <div class="flex items-center gap-1.5">
              <DfButton v-if="paymentActions(pay).approve" size="xs" variant="primary" :loading="busy" @click="runOp(() => playDeepApi.resolvePayment(gameKey, String(pay.id || pay.payment_id), { accepted: true }))">{{ t('paymentApprove') }}</DfButton>
              <DfButton v-if="paymentActions(pay).reject" size="xs" variant="danger" :loading="busy" @click="runOp(() => playDeepApi.resolvePayment(gameKey, String(pay.id || pay.payment_id), { accepted: false }))">{{ t('paymentReject') }}</DfButton>
              <span v-if="!paymentActions(pay).actionable" class="text-[11px] text-[var(--text-muted)]">{{ t('waiting') }}</span>
            </div>
          </div>
        </div>
        <div class="space-y-2 pt-2 border-t border-[var(--border-subtle)]" data-testid="payment-history-section">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div class="text-xs font-semibold text-[var(--text-primary)]">{{ t('paymentHistoryTitle') }}</div>
              <p class="text-[11px] text-[var(--text-muted)] mt-0.5">
                {{ isGm ? t('paymentHistorySubtitleGm') : t('paymentHistorySubtitleOwn') }}
              </p>
            </div>
          </div>
          <PlayPaymentHistory
            :game="game"
            :players="players"
            :is-gm="isGm"
            :active-user-id="activeUserId"
          />
        </div>
      </div>

      <AdventureWorkbenchTab
        v-else-if="activeTab === 'adventure'"
        :data="adventureData"
        :is-gm="isGm"
        :busy="busy"
        @complete-node="(nodeId) => runOp(() => rulesetsApi.submitIntent(gameKey, { type: 'adventure.node.complete', node_id: nodeId }))"
        @choose-branch="(nodeId, choiceId) => runOp(() => rulesetsApi.submitIntent(gameKey, { type: isGm ? 'adventure.node.complete' : 'adventure.choice.request', node_id: nodeId, choice_id: choiceId }))"
        @dismiss-suggestion="(proposalId) => runOp(() => rulesetsApi.submitIntent(gameKey, { type: 'adventure.completion_suggestion.dismiss', proposal_id: proposalId }))"
      />

      <RunStoryWorkbenchTab
        v-else-if="activeTab === 'runStory'"
        :data="runStoryData"
        :is-gm="isGm"
        :busy="busy"
        @generate="(kind) => runOp(() => playDeepApi.runStoryGenerate(gameKey, kind, { run_id: runStoryRunId() }))"
        @action="(action) => runOp(() => playDeepApi.runStoryAction(gameKey, action, runStoryActionPayload(action)))"
        @adventure-draft="runOp(() => playDeepApi.runStoryAdventureDraft(gameKey, runStoryAdventureDraftPayload()))"
        @export="exportRunStory"
      />

      <RecoveryTab
        v-else-if="activeTab === 'recovery'"
        :recovery-data="recoveryData"
        :active-user-id="activeUserId"
        :is-gm="isGm"
        :busy="busy"
        @recovery-action="(action, extra) => runOp(() => playDeepApi.recoveryMutate(gameKey, action, { ...recoveryMeta(), ...extra }))"
      />

      <CheckModesTab
        v-else-if="activeTab === 'checkModes'"
        :check-modes-data="checkModesData"
        :players="players"
        :is-gm="isGm"
        :busy="busy"
        @check-mode="(uid, op, mode) => runOp(() => playDeepApi.checkModeSeat(gameKey, uid, op, checkModePayloadFor(uid, mode)))"
      />

      <MediaWorkbenchTab
        v-else-if="activeTab === 'media'"
        :speakers-data="speakersData"
        :storyboard-data="storyboardData"
        :is-gm="isGm"
        :busy="busy"
        @merge-speakers="(src, tgt) => runOp(() => playDeepApi.mergeStorySpeakers(gameKey, { source_id: src, target_id: tgt }))"
        @analyze-storyboard="runOp(() => playDeepApi.analyzeStoryboard(gameKey))"
        @generate-round-image="runOp(() => playDeepApi.generateCurrentRoundImage(gameKey))"
        @open-storyboard-modal="emit('update:open', false); emit('open-storyboard')"
      />

      <RoomTravelWorkbenchTab
        v-else
        :raw-game="rawGame"
        :health-data="healthData"
        :travel-data="travelData"
        :is-gm="isGm"
        :busy="busy"
        @set-mode="(solo) => runOp(() => playDeepApi.setMode(gameKey, solo))"
        @set-player-access="(val) => runOp(() => playDeepApi.setPlayerAccess(gameKey, { open: val }))"
        @set-gm-style="(txt) => runOp(() => playDeepApi.setGmStyle(gameKey, { gm_style: txt ? { custom_instructions: txt } : null }))"
        @set-reward-policy="(mode) => runOp(() => playDeepApi.setRewardPolicy(gameKey, { mode }))"
        @set-away-policy="(pol) => runOp(() => playDeepApi.setAwayPolicy(gameKey, { away_control_policy: pol }))"
        @health-action="(id, act) => runOp(() => playDeepApi.healthAction(gameKey, id, act))"
        @travel-decide="(ok, reqId) => runOp(() => playDeepApi.travelDecide(gameKey, ok, { request_id: reqId }))"
      />
    </div>
  </DfModal>
</template>
