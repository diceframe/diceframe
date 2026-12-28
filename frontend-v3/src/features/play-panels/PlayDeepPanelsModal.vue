<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Coins, Compass, Dices, HeartPulse, Image as ImageIcon, RefreshCw, ScrollText, Sliders } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { errorMessage } from '@/api/client'
import { downloadResponse } from '@/lib/browser'
import type { CurrencySystem } from '@/lib/currency'
import type { GameDetail, PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { playDeepApi, rulesetsApi, type JsonRecord } from '@/features/rulesets/api'
import AdventureWorkbenchTab from './AdventureWorkbenchTab.vue'
import CheckModesTab from './CheckModesTab.vue'
import MediaWorkbenchTab from './MediaWorkbenchTab.vue'
import PlayEconomyWorkbenchTab from './PlayEconomyWorkbenchTab.vue'
import RecoveryTab from './RecoveryTab.vue'
import RoomTravelWorkbenchTab from './RoomTravelWorkbenchTab.vue'
import RunStoryWorkbenchTab from './RunStoryWorkbenchTab.vue'

export type DeepWorkbenchTab = 'economy' | 'adventure' | 'runStory' | 'recovery' | 'checkModes' | 'media' | 'room'

const props = withDefaults(defineProps<{
  open: boolean
  gameKey: string
  game: GameDetail | null
  players: PlayerSeat[]
  activeUserId: string
  isGm?: boolean
  initialTab?: DeepWorkbenchTab
  currencySystem?: CurrencySystem | null
  currencyFallbackLabel?: string
  latestRound?: number
}>(), {
  isGm: false,
  currencySystem: null,
  currencyFallbackLabel: '',
  latestRound: 0,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  refresh: []
  'open-storyboard': []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const activeTab = ref<DeepWorkbenchTab>('economy')
const loading = ref(false)
const busy = ref(false)

const adventureData = ref<JsonRecord | null>(null)
const runStoryData = ref<JsonRecord | null>(null)
const runStoryPlanDraft = ref<JsonRecord | null>(null)
const runStoryFinaleDraft = ref<{ epilogue?: string; recap?: string } | null>(null)
const recoveryData = ref<JsonRecord | null>(null)
const checkModesData = ref<JsonRecord | null>(null)
const recoverySupported = ref(false)
const checkModesSupported = ref(false)
const speakersData = ref<JsonRecord | null>(null)
const storyboardData = ref<JsonRecord | null>(null)
const healthData = ref<JsonRecord | null>(null)
const travelData = ref<JsonRecord | null>(null)

const rawGame = computed(() => (props.game || {}) as unknown as JsonRecord)
const lifecycleStatus = computed(() => {
  const lc = rawGame.value.run_lifecycle
  return lc && typeof lc === 'object' ? String((lc as JsonRecord).status || 'playing') : 'playing'
})

const visibleTabs = computed(() => {
  const showRunStoryToPlayers = lifecycleStatus.value === 'preparing' || lifecycleStatus.value === 'ended'
  const all = [
    { id: 'economy' as const, label: t('playDeepTabEconomy'), icon: Coins, gmOnly: false },
    { id: 'adventure' as const, label: t('playDeepTabAdventure'), icon: Compass, gmOnly: false },
    { id: 'runStory' as const, label: t('playDeepTabRunStory'), icon: ScrollText, gmOnly: !showRunStoryToPlayers },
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

function runStoryCarryPayload(): JsonRecord {
  const deliveries = Array.isArray(runStoryData.value?.carry_deliveries) ? (runStoryData.value!.carry_deliveries as JsonRecord[]) : []
  const pending = deliveries.find(d => d.status !== 'delivered')
  return {
    run_id: runStoryRunId(),
    delivery_id: String(pending?.id || `carry_${Date.now().toString(36)}`),
  }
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

function checkModePayloadFor(userId: string, mode?: string, reason?: string) {
  const data = (checkModesData.value || {}) as JsonRecord
  const seats = Array.isArray(data.seats) ? (data.seats as JsonRecord[]) : []
  const seat = seats.find(s => String(s.uid || s.user_id) === userId)
  return {
    expected_revision: Number(data.revision ?? 0),
    run_id: String(data.run_id || rawGame.value.run_id || ''),
    context_id: String(seat?.context_id || ''),
    ...(mode ? { mode } : {}),
    ...(reason ? { reason } : {}),
  }
}

async function loadTab() {
  if (!props.gameKey) return
  loading.value = true
  try {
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

async function handleGeneratePlan(instructions: string) {
  if (busy.value || !props.gameKey) return
  busy.value = true
  try {
    const res = await playDeepApi.runStoryGenerate(props.gameKey, 'plan', {
      run_id: runStoryRunId(),
      instructions,
    })
    const draft = res.draft && typeof res.draft === 'object' ? (res.draft as JsonRecord) : null
    if (draft?.plan) {
      runStoryPlanDraft.value = draft
      toast.success(t('runStoryDraftGenerated'))
    } else {
      toast.success(t('saved'))
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function handleAdoptPlan(payload: JsonRecord) {
  await runOp(async () => {
    await playDeepApi.runStoryAction(props.gameKey, 'plan', payload)
    runStoryPlanDraft.value = null
  }, t('runStoryPlanAdopted'))
}

async function handleGenerateFinale(jobId: string) {
  if (busy.value || !props.gameKey || !jobId) return
  busy.value = true
  try {
    const res = await playDeepApi.runStoryGenerate(props.gameKey, 'finale', {
      run_id: runStoryRunId(),
      job_id: jobId,
    })
    const draft = res.draft && typeof res.draft === 'object' ? (res.draft as JsonRecord) : null
    if (draft) {
      runStoryFinaleDraft.value = {
        epilogue: typeof draft.epilogue === 'string' ? draft.epilogue : '',
        recap: typeof draft.recap === 'string' ? draft.recap : '',
      }
      toast.success(t('runStoryFinaleDraftGenerated'))
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function exportRunStory() {
  try {
    const res = await playDeepApi.runStoryExport(props.gameKey)
    await downloadResponse(res, `${props.gameKey}-run-recap.json`)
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
  runStoryPlanDraft.value = null
  runStoryFinaleDraft.value = null
})
watch(activeTab, () => {
  if (props.open) void loadTab()
})
</script>

<template>
  <DfModal :open="open" :title="t('playDeepWorkbench')" size="xl" @update:open="emit('update:open', $event)">
    <div class="space-y-4">
      <div class="flex items-center justify-between gap-2 pb-3 border-b border-[var(--border-subtle)]">
        <div class="flex flex-nowrap overflow-x-auto df-no-scrollbar sm:flex-wrap gap-1.5 min-w-0 flex-1" role="tablist">
          <DfButton
            v-for="tab in visibleTabs"
            :key="tab.id"
            size="xs"
            :variant="activeTab === tab.id ? 'accent-soft' : 'ghost'"
            class="shrink-0 whitespace-nowrap"
            role="tab"
            :aria-selected="activeTab === tab.id"
            :data-testid="`workbench-tab-${tab.id}`"
            @click="activeTab = tab.id"
          >
            <component :is="tab.icon" class="h-3.5 w-3.5" />
            <span>{{ tab.label }}</span>
          </DfButton>
        </div>
        <DfButton size="xs" variant="outline" class="shrink-0" :loading="loading" :title="t('refresh')" :aria-label="t('refresh')" @click="loadTab">
          <RefreshCw class="h-3.5 w-3.5" />
        </DfButton>
      </div>

      <PlayEconomyWorkbenchTab
        v-if="activeTab === 'economy'"
        :game-key="gameKey"
        :game="game"
        :players="players"
        :active-user-id="activeUserId"
        :is-gm="isGm"
        :busy="busy"
        :currency-system="currencySystem"
        :currency-fallback-label="currencyFallbackLabel"
        @refresh="emit('refresh')"
        @resolve-payment="(id, accepted) => runOp(() => playDeepApi.resolvePayment(gameKey, id, { accepted }))"
      />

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
        :latest-round="latestRound"
        :plan-draft="runStoryPlanDraft"
        :finale-draft="runStoryFinaleDraft"
        @generate-plan="handleGeneratePlan"
        @adopt-plan="handleAdoptPlan"
        @discard-plan="runStoryPlanDraft = null"
        @advance-scene="(payload) => runOp(() => playDeepApi.runStoryAction(gameKey, 'advance', payload))"
        @prepare-finale="runOp(() => playDeepApi.runStoryAction(gameKey, 'prepare', { run_id: runStoryRunId() }))"
        @generate-finale="handleGenerateFinale"
        @save-materials="(payload) => runOp(() => playDeepApi.runStoryAction(gameKey, 'materials', payload))"
        @commit-finale="(payload) => runOp(() => playDeepApi.runStoryAction(gameKey, 'commit', payload))"
        @cancel-finale="(jobId) => runOp(() => playDeepApi.runStoryAction(gameKey, 'cancel', { run_id: runStoryRunId(), job_id: jobId }))"
        @settle-intermission="(receiptId) => runOp(() => playDeepApi.runStoryAction(gameKey, 'intermission', { run_id: runStoryRunId(), receipt_id: receiptId }))"
        @carry="runOp(() => playDeepApi.runStoryAction(gameKey, 'carry', runStoryCarryPayload()))"
        @adventure-draft="runOp(() => playDeepApi.runStoryAdventureDraft(gameKey, runStoryAdventureDraftPayload()))"
        @export="exportRunStory"
      />

      <RecoveryTab
        v-else-if="activeTab === 'recovery'"
        :recovery-data="recoveryData"
        :players="players"
        :active-user-id="activeUserId"
        :is-gm="isGm"
        :busy="busy"
        @recovery-action="(action, extra) => runOp(() => playDeepApi.recoveryMutate(gameKey, action, { ...recoveryMeta(), ...extra }))"
      />

      <CheckModesTab
        v-else-if="activeTab === 'checkModes'"
        :check-modes-data="checkModesData"
        :players="players"
        :active-user-id="activeUserId"
        :is-gm="isGm"
        :busy="busy"
        @check-mode="(uid, op, mode, reason) => runOp(() => playDeepApi.checkModeSeat(gameKey, uid, op, checkModePayloadFor(uid, mode, reason)))"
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
        :currency-system="currencySystem"
        :currency-fallback-label="currencyFallbackLabel"
        @set-mode="(solo) => runOp(() => playDeepApi.setMode(gameKey, solo))"
        @set-player-access="(val) => runOp(() => playDeepApi.setPlayerAccess(gameKey, { open: val }))"
        @set-gm-style="(txt) => runOp(() => playDeepApi.setGmStyle(gameKey, { gm_style: txt ? { custom_instructions: txt } : null }))"
        @set-reward-policy="(policy) => runOp(() => playDeepApi.setRewardPolicy(gameKey, policy), t('rewardPolicySaved'))"
        @set-away-policy="(pol) => runOp(() => playDeepApi.setAwayPolicy(gameKey, { away_control_policy: pol }))"
        @health-action="(id, act) => runOp(() => playDeepApi.healthAction(gameKey, id, act))"
        @travel-decide="(ok, reqId) => runOp(() => playDeepApi.travelDecide(gameKey, ok, { request_id: reqId }))"
      />
    </div>
  </DfModal>
</template>
