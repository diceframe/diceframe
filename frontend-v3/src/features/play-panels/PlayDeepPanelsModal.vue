<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Activity, BookMarked, Coins, Compass, Download, HeartPulse, Image as ImageIcon, RefreshCw, ScrollText, Sliders, Sparkles, Users } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { errorMessage } from '@/api/client'
import { downloadResponse } from '@/lib/browser'
import type { GameDetail, PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { playDeepApi, rulesetsApi, type JsonRecord } from '@/features/rulesets/api'

const props = defineProps<{
  open: boolean
  gameKey: string
  game: GameDetail | null
  players: PlayerSeat[]
  activeUserId: string
  initialTab?: 'economy' | 'adventure' | 'runStory' | 'recovery' | 'media' | 'room'
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  refresh: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const activeTab = ref<'economy' | 'adventure' | 'runStory' | 'recovery' | 'media' | 'room'>('economy')
const loading = ref(false)
const busy = ref(false)

const payPayerUid = ref('')
const payRecipientUid = ref('')
const payReason = ref('')
const payAmount = ref(10)
const rewardResourceKey = ref('')

// Adventure & Run Story
const adventureData = ref<JsonRecord | null>(null)
const runStoryData = ref<JsonRecord | null>(null)

// Recovery & Check Modes
const recoveryData = ref<JsonRecord | null>(null)
const checkModesData = ref<JsonRecord | null>(null)
const recReason = ref('')

// Speakers & Storyboard
const speakersData = ref<JsonRecord | null>(null)
const storyboardData = ref<JsonRecord | null>(null)
const mergeSourceId = ref('')
const mergeTargetId = ref('')

// Room / Health / Travel
const healthData = ref<JsonRecord | null>(null)
const travelData = ref<JsonRecord | null>(null)
const gmStyleDraft = ref('')
const rewardPolicyDraft = ref('auto_small_cash')
const awayPolicyDraft = ref('pause')

const rawGame = computed(() => (props.game || {}) as unknown as JsonRecord)

const pendingPayments = computed<JsonRecord[]>(() => {
  const list = rawGame.value.economy_proposals || rawGame.value.pending_payments || rawGame.value.payments
  return Array.isArray(list) ? (list as JsonRecord[]) : []
})

const playerOptions = computed(() =>
  props.players.map(p => ({ value: p.user_id, label: String(p.character_name || p.name || p.user_id) })),
)

const speakersList = computed<JsonRecord[]>(() => {
  const raw = speakersData.value?.speakers || speakersData.value?.items
  return Array.isArray(raw) ? (raw as JsonRecord[]) : []
})

const speakerOptions = computed(() =>
  speakersList.value.map(s => ({ value: String(s.id || s.speaker_id || s.name || ''), label: String(s.name || s.id || '') })),
)

const healthEvents = computed<JsonRecord[]>(() => {
  const raw = healthData.value?.events || healthData.value?.issues || healthData.value?.items
  return Array.isArray(raw) ? (raw as JsonRecord[]) : []
})

const recoveryPending = computed<JsonRecord[]>(() => {
  const raw = recoveryData.value?.sources || recoveryData.value?.requests || recoveryData.value?.pending || recoveryData.value?.items
  if (Array.isArray(raw)) return raw as JsonRecord[]
  if (raw && typeof raw === 'object') return Object.values(raw as Record<string, JsonRecord>)
  return []
})

const checkModeSeats = computed<JsonRecord[]>(() => {
  const raw = checkModesData.value?.seats
  return Array.isArray(raw) ? (raw as JsonRecord[]) : []
})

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
  const seat = checkModeSeats.value.find(s => String(s.uid || s.user_id) === userId)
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
      const [rec, cm] = await Promise.all([
        playDeepApi.recovery(props.gameKey).catch(() => null),
        playDeepApi.checkModes(props.gameKey).catch(() => null),
      ])
      recoveryData.value = rec
      checkModesData.value = cm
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
      const gmOverride = rawGame.value.gm_style_override
      gmStyleDraft.value = typeof gmOverride === 'object' && gmOverride !== null
        ? String((gmOverride as JsonRecord).custom_instructions || '')
        : String(rawGame.value.gm_style || '')
      const rp = (rawGame.value.economy_reward_policy || rawGame.value.reward_policy) as JsonRecord | undefined
      if (rp?.mode === 'auto_small_cash' || rp?.mode === 'gm_confirm') rewardPolicyDraft.value = String(rp.mode)
      const ap = String(rawGame.value.away_control_policy || '')
      if (ap === 'pause' || ap === 'ai_takeover') awayPolicyDraft.value = ap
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
  if (!payReason.value.trim()) return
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

async function resolvePayment(paymentId: string, approve: boolean) {
  await runOp(() =>
    playDeepApi.resolvePayment(props.gameKey, paymentId, {
      accepted: approve,
    }),
  )
}

async function completeAdventureNode(nodeId?: string) {
  await runOp(() =>
    rulesetsApi.submitIntent(props.gameKey, {
      type: 'adventure.node.complete',
      ...(nodeId ? { node_id: nodeId } : {}),
    }),
  )
}

async function chooseAdventureBranch(choiceId: string) {
  await runOp(() =>
    rulesetsApi.submitIntent(props.gameKey, {
      type: 'adventure.choice.request',
      choice_id: choiceId,
    }),
  )
}

async function exportRunStory() {
  try {
    const res = await playDeepApi.runStoryExport(props.gameKey)
    await downloadResponse(res, `${props.gameKey}-story.md`)
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function mergeSpeakers() {
  if (!mergeSourceId.value || !mergeTargetId.value || mergeSourceId.value === mergeTargetId.value) return
  await runOp(() =>
    playDeepApi.mergeStorySpeakers(props.gameKey, {
      source_id: mergeSourceId.value,
      target_id: mergeTargetId.value,
    }),
  )
}

watch(() => props.open, (isOpen) => {
  if (!isOpen) return
  if (props.initialTab && activeTab.value !== props.initialTab) {
    activeTab.value = props.initialTab
    return
  }
  void loadTab()
})
watch(activeTab, () => {
  if (props.open) void loadTab()
})
</script>

<template>
  <DfModal :open="open" :title="t('playDeepWorkbench')" size="xl" @update:open="emit('update:open', $event)">
    <div class="space-y-4">
      <!-- Tabs -->
      <div class="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[var(--border-subtle)]">
        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="tab in ([
              { id: 'economy', label: t('playDeepTabEconomy'), icon: Coins },
              { id: 'adventure', label: t('playDeepTabAdventure'), icon: Compass },
              { id: 'runStory', label: t('playDeepTabRunStory'), icon: ScrollText },
              { id: 'recovery', label: t('playDeepTabRecovery'), icon: HeartPulse },
              { id: 'media', label: t('playDeepTabMedia'), icon: ImageIcon },
              { id: 'room', label: t('playDeepTabRoom'), icon: Sliders },
            ] as const)"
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
        <DfButton size="xs" variant="outline" :loading="loading" @click="loadTab">
          <RefreshCw class="h-3.5 w-3.5" />
        </DfButton>
      </div>

      <!-- TAB 1: Economy & Payments -->
      <div v-if="activeTab === 'economy'" class="space-y-4">
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
          <div class="text-xs font-semibold text-[var(--text-primary)]">{{ t('paymentCreateTitle') }}</div>
          <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
            <DfSelect v-model="payPayerUid" :options="playerOptions" />
            <DfSelect v-model="payRecipientUid" :options="playerOptions" />
            <input
              v-model.number="payAmount"
              type="number"
              :placeholder="t('paymentAmountPlaceholder')"
              class="h-9 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 text-xs font-mono"
            >
          </div>
          <div class="flex gap-2">
            <input
              v-model="payReason"
              type="text"
              :placeholder="t('paymentReasonPlaceholder')"
              class="flex-1 h-9 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 text-xs"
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
            </div>
            <div class="flex gap-1.5">
              <DfButton size="xs" variant="primary" :loading="busy" @click="resolvePayment(String(pay.id || pay.payment_id), true)">{{ t('paymentApprove') }}</DfButton>
              <DfButton size="xs" variant="danger" :loading="busy" @click="resolvePayment(String(pay.id || pay.payment_id), false)">{{ t('paymentReject') }}</DfButton>
            </div>
          </div>
        </div>
      </div>

      <!-- TAB 2: Adventure Projection -->
      <div v-else-if="activeTab === 'adventure'" class="space-y-3">
        <div v-if="adventureData" class="space-y-3">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <strong class="text-sm text-[var(--text-primary)]">{{ adventureData.title || adventureData.current_node_title || t('playDeepTabAdventure') }}</strong>
            <DfButton size="xs" variant="primary" :loading="busy" @click="completeAdventureNode(String(adventureData.current_node_id || ''))">
              {{ t('adventureCompleteNode') }}
            </DfButton>
          </div>
          <div v-if="Array.isArray(adventureData.choices) && adventureData.choices.length" class="flex flex-wrap gap-2">
            <DfButton
              v-for="(ch, idx) in (adventureData.choices as JsonRecord[])"
              :key="idx"
              size="xs"
              variant="outline"
              :loading="busy"
              @click="chooseAdventureBranch(String(ch.id || ch.choice_id || idx))"
            >
              {{ t('adventureChooseBranch') }}: {{ ch.label || ch.title || ch.id }}
            </DfButton>
          </div>
          <details class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5">
            <summary class="text-[11px] font-medium text-[var(--text-muted)] cursor-pointer">{{ t('viewRawJson') }}</summary>
            <pre class="mt-2 text-[11px] font-mono text-[var(--text-secondary)] overflow-auto max-h-56">{{ JSON.stringify(adventureData, null, 2) }}</pre>
          </details>
        </div>
        <div v-else class="py-8 text-center text-xs text-[var(--text-muted)]">{{ t('noData') }}</div>
      </div>

      <!-- TAB 3: Run Story Arc & Finale / Carry-Over -->
      <div v-else-if="activeTab === 'runStory'" class="space-y-3">
        <div class="flex flex-wrap gap-2">
          <DfButton size="xs" variant="outline" :loading="busy" @click="runOp(() => playDeepApi.runStoryGenerate(gameKey, 'plan'))">
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('runStoryPlan') }}</span>
          </DfButton>
          <DfButton size="xs" variant="outline" :loading="busy" @click="runOp(() => playDeepApi.runStoryGenerate(gameKey, 'finale'))">
            <BookMarked class="h-3.5 w-3.5" />
            <span>{{ t('runStoryFinale') }}</span>
          </DfButton>
          <DfButton size="xs" variant="outline" :loading="busy" @click="runOp(() => playDeepApi.runStoryAction(gameKey, 'advance'))">
            {{ t('profileAdvance') }}
          </DfButton>
          <DfButton size="xs" variant="outline" :loading="busy" @click="runOp(() => playDeepApi.runStoryAction(gameKey, 'carry'))">
            {{ t('runStoryCarry') }}
          </DfButton>
          <DfButton size="xs" variant="outline" :loading="busy" @click="runOp(() => playDeepApi.runStoryAdventureDraft(gameKey))">
            {{ t('runStoryAdventureDraft') }}
          </DfButton>
          <DfButton size="xs" variant="primary" @click="exportRunStory">
            <Download class="h-3.5 w-3.5" />
            <span>{{ t('runStoryExport') }}</span>
          </DfButton>
        </div>
        <details v-if="runStoryData" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5">
          <summary class="text-[11px] font-medium text-[var(--text-muted)] cursor-pointer">{{ t('viewRawJson') }}</summary>
          <pre class="mt-2 text-[11px] font-mono text-[var(--text-secondary)] overflow-auto max-h-64">{{ JSON.stringify(runStoryData, null, 2) }}</pre>
        </details>
        <div v-else class="py-8 text-center text-xs text-[var(--text-muted)]">{{ t('noData') }}</div>
      </div>

      <!-- TAB 4: Resource Recovery & Check-Mode Negotiation -->
      <div v-else-if="activeTab === 'recovery'" class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
          <div class="text-xs font-semibold text-[var(--text-primary)]">{{ t('playDeepTabRecovery') }}</div>
          <div class="flex gap-2">
            <input
              v-model="recReason"
              type="text"
              :placeholder="t('recoveryReasonPlaceholder')"
              class="flex-1 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs"
            >
            <DfButton
              size="xs"
              variant="primary"
              :loading="busy"
              @click="runOp(() => playDeepApi.recoveryMutate(gameKey, 'request', { ...recoveryMeta(), kind: 'overnight', actor_uid: activeUserId }))"
            >
              {{ t('recoveryRequest') }}
            </DfButton>
          </div>
          <div class="flex flex-wrap gap-1.5">
            <DfButton
              size="xs"
              variant="outline"
              :loading="busy"
              :disabled="!recoveryPending.length"
              @click="runOp(() => playDeepApi.recoveryMutate(gameKey, 'claim', { ...recoveryMeta(), source_id: String(recoveryPending[0]?.id || recoveryPending[0]?.source_id || '') }))"
            >
              {{ t('recoveryClaim') }}
            </DfButton>
            <input v-model="rewardResourceKey" type="text" :placeholder="t('resourceKeyPlaceholder')" class="h-7 w-28 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs font-mono">
            <DfButton
              size="xs"
              variant="outline"
              :loading="busy"
              :disabled="!rewardResourceKey.trim()"
              @click="runOp(() => playDeepApi.recoveryMutate(gameKey, 'reward', { ...recoveryMeta(), actor_uid: activeUserId, resource_key: rewardResourceKey.trim(), resource_delta: 1, reason: recReason.trim() || t('recoveryReward') }))"
            >
              {{ t('recoveryReward') }}
            </DfButton>
            <DfButton
              size="xs"
              variant="outline"
              :loading="busy"
              :disabled="!Array.isArray(recoveryData?.intermissions) || !(recoveryData?.intermissions as JsonRecord[]).length"
              @click="runOp(() => playDeepApi.recoveryMutate(gameKey, 'luck', { ...recoveryMeta(), intermission_id: String(((recoveryData?.intermissions as JsonRecord[] | undefined)?.[0]?.id) || '') }))"
            >
              {{ t('recoveryLuck') }}
            </DfButton>
          </div>
          <div v-for="(req, idx) in recoveryPending" :key="idx" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 flex items-center justify-between gap-2 text-xs">
            <span class="truncate">{{ req.reason || req.kind || req.id || req.actor_uid }}</span>
            <div class="flex gap-1">
              <DfButton size="xs" variant="primary" :loading="busy" @click="runOp(() => playDeepApi.recoveryMutate(gameKey, 'approve', { ...recoveryMeta(), source_id: String(req.id || req.source_id || '') }))">{{ t('recoveryApprove') }}</DfButton>
              <DfButton size="xs" variant="danger" :loading="busy" @click="runOp(() => playDeepApi.recoveryMutate(gameKey, 'reject', { ...recoveryMeta(), source_id: String(req.id || req.source_id || '') }))">{{ t('recoveryReject') }}</DfButton>
            </div>
          </div>
        </div>

        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
          <div class="text-xs font-semibold text-[var(--text-primary)]">{{ t('checkModeTitle') }}</div>
          <div v-for="p in players" :key="p.user_id" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span class="font-medium text-[var(--text-primary)]">{{ p.character_name || p.name || p.user_id }}</span>
            <div class="flex flex-wrap gap-1">
              <DfButton size="xs" variant="outline" :loading="busy" @click="runOp(() => playDeepApi.checkModeSeat(gameKey, p.user_id, 'request', checkModePayloadFor(p.user_id, 'advantage')))">{{ t('checkModeRequest') }}</DfButton>
              <DfButton size="xs" variant="primary" :loading="busy" @click="runOp(() => playDeepApi.checkModeSeat(gameKey, p.user_id, 'grant', checkModePayloadFor(p.user_id, 'advantage')))">{{ t('checkModeGrant') }}</DfButton>
              <DfButton size="xs" variant="ghost" :loading="busy" @click="runOp(() => playDeepApi.checkModeSeat(gameKey, p.user_id, 'clear', checkModePayloadFor(p.user_id)))">{{ t('checkModeClear') }}</DfButton>
            </div>
          </div>
          <details v-if="checkModesData" class="rounded-lg bg-[var(--bg-surface-1)] p-2">
            <summary class="text-[10.5px] text-[var(--text-muted)] cursor-pointer">{{ t('viewRawJson') }}</summary>
            <pre class="mt-1.5 text-[10.5px] font-mono text-[var(--text-muted)] overflow-auto max-h-28">{{ JSON.stringify(checkModesData, null, 2) }}</pre>
          </details>
        </div>
      </div>

      <!-- TAB 5: Story Speakers & Storyboard Illustrations -->
      <div v-else-if="activeTab === 'media'" class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
          <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
            <Users class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('speakersMergeTitle') }}</span>
          </div>
          <div v-if="speakerOptions.length >= 2" class="space-y-2">
            <DfSelect v-model="mergeSourceId" :options="speakerOptions" />
            <DfSelect v-model="mergeTargetId" :options="speakerOptions" />
            <DfButton size="xs" variant="primary" :loading="busy" @click="mergeSpeakers">{{ t('speakersMergeTitle') }}</DfButton>
          </div>
          <div class="space-y-1.5 max-h-48 overflow-y-auto">
            <div v-for="(sp, idx) in speakersList" :key="idx" class="px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface-1)] text-xs flex items-center justify-between">
              <span>{{ sp.name || sp.id }}</span>
              <span class="font-mono text-[10.5px] text-[var(--text-muted)]">{{ sp.lines_count ?? '' }}</span>
            </div>
          </div>
        </div>

        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
          <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
            <ImageIcon class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('playDeepTabMedia') }}</span>
          </div>
          <div class="flex flex-wrap gap-2">
            <DfButton size="xs" variant="outline" :loading="busy" @click="runOp(() => playDeepApi.analyzeStoryboard(gameKey))">
              <Sparkles class="h-3.5 w-3.5" />
              <span>{{ t('storyboardAnalyze') }}</span>
            </DfButton>
            <DfButton size="xs" variant="primary" :loading="busy" @click="runOp(() => playDeepApi.generateCurrentRoundImage(gameKey))">
              <ImageIcon class="h-3.5 w-3.5" />
              <span>{{ t('storyboardGenerateRound') }}</span>
            </DfButton>
          </div>
          <details v-if="storyboardData" class="rounded-lg bg-[var(--bg-surface-1)] p-2">
            <summary class="text-[11px] text-[var(--text-muted)] cursor-pointer">{{ t('viewRawJson') }}</summary>
            <pre class="mt-1.5 text-[11px] font-mono text-[var(--text-secondary)] overflow-auto max-h-40">{{ JSON.stringify(storyboardData, null, 2) }}</pre>
          </details>
        </div>
      </div>

      <!-- TAB 6: GM Room Controls, Health & Travel -->
      <div v-else class="space-y-4">
        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
            <div class="flex items-center justify-between gap-2 text-xs">
              <span class="font-medium text-[var(--text-primary)]">{{ t('roomSoloToggle') }}</span>
              <DfButton size="xs" variant="outline" :loading="busy" @click="runOp(() => playDeepApi.setMode(gameKey, !Boolean(rawGame.solo_mode)))">
                {{ rawGame.solo_mode ? t('soloMode') : t('party') }}
              </DfButton>
            </div>
            <div class="flex items-center justify-between gap-2 text-xs">
              <span class="font-medium text-[var(--text-primary)]">{{ t('roomPlayerAccess') }}</span>
              <div class="flex gap-1.5">
                <DfButton size="xs" variant="outline" :loading="busy" @click="runOp(() => playDeepApi.setPlayerAccess(gameKey, { open: true }))">ON</DfButton>
                <DfButton size="xs" variant="ghost" :loading="busy" @click="runOp(() => playDeepApi.setPlayerAccess(gameKey, { open: false }))">OFF</DfButton>
              </div>
            </div>
            <div class="space-y-1.5">
              <label class="text-[11px] text-[var(--text-muted)]">{{ t('roomGmStyle') }}</label>
              <div class="flex gap-1.5">
                <input v-model="gmStyleDraft" type="text" class="flex-1 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs">
                <DfButton
                  size="xs"
                  variant="primary"
                  :loading="busy"
                  @click="runOp(() => playDeepApi.setGmStyle(gameKey, { gm_style: gmStyleDraft.trim() ? { custom_instructions: gmStyleDraft.trim() } : null }))"
                >
                  {{ t('save') }}
                </DfButton>
              </div>
            </div>
            <div class="grid grid-cols-2 gap-2">
              <div class="space-y-1">
                <label class="text-[11px] text-[var(--text-muted)]">{{ t('roomRewardPolicy') }}</label>
                <DfSelect
                  v-model="rewardPolicyDraft"
                  :options="[{ value: 'auto_small_cash', label: t('rewardPolicyAutoSmall') }, { value: 'gm_confirm', label: t('rewardPolicyGmConfirm') }]"
                  @update:model-value="(v) => runOp(() => playDeepApi.setRewardPolicy(gameKey, { mode: String(v) }))"
                />
              </div>
              <div class="space-y-1">
                <label class="text-[11px] text-[var(--text-muted)]">{{ t('roomAwayPolicy') }}</label>
                <DfSelect
                  v-model="awayPolicyDraft"
                  :options="[{ value: 'pause', label: t('awayPolicyPause') }, { value: 'ai_takeover', label: t('awayPolicyAiTakeover') }]"
                  @update:model-value="(v) => runOp(() => playDeepApi.setAwayPolicy(gameKey, { away_control_policy: String(v) }))"
                />
              </div>
            </div>
          </div>

          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
            <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
              <Activity class="h-4 w-4 text-[var(--accent-strong)]" />
              <span>{{ t('roomHealthTitle') }}</span>
            </div>
            <div v-if="!healthEvents.length" class="text-xs text-[var(--text-muted)]">{{ t('noData') }}</div>
            <div v-for="(ev, idx) in healthEvents" :key="idx" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 flex items-center justify-between gap-2 text-xs">
              <span class="truncate">{{ ev.message || ev.code || ev.id }}</span>
              <div class="flex gap-1">
                <DfButton size="xs" variant="primary" :loading="busy" @click="runOp(() => playDeepApi.healthAction(gameKey, String(ev.id || ev.event_id), 'resolve'))">{{ t('roomHealthResolve') }}</DfButton>
                <DfButton size="xs" variant="ghost" :loading="busy" @click="runOp(() => playDeepApi.healthAction(gameKey, String(ev.id || ev.event_id), 'ignore'))">{{ t('roomHealthIgnore') }}</DfButton>
              </div>
            </div>

            <div class="pt-2 border-t border-[var(--border-subtle)] flex items-center justify-between gap-2">
              <span class="text-xs font-semibold text-[var(--text-primary)]">{{ t('roomTravelTitle') }}</span>
              <div class="flex gap-1.5">
                <DfButton size="xs" variant="primary" :loading="busy" @click="runOp(() => playDeepApi.travelDecide(gameKey, true, { request_id: String((travelData?.pending as JsonRecord | undefined)?.request_id || travelData?.request_id || '') }))">{{ t('approve') }}</DfButton>
                <DfButton size="xs" variant="danger" :loading="busy" @click="runOp(() => playDeepApi.travelDecide(gameKey, false, { request_id: String((travelData?.pending as JsonRecord | undefined)?.request_id || travelData?.request_id || '') }))">{{ t('reject') }}</DfButton>
              </div>
            </div>
            <details v-if="travelData" class="rounded-lg bg-[var(--bg-surface-1)] p-2">
              <summary class="text-[10.5px] text-[var(--text-muted)] cursor-pointer">{{ t('viewRawJson') }}</summary>
              <pre class="mt-1.5 text-[10.5px] font-mono text-[var(--text-muted)] overflow-auto max-h-24">{{ JSON.stringify(travelData, null, 2) }}</pre>
            </details>
          </div>
        </div>
      </div>
    </div>
  </DfModal>
</template>
