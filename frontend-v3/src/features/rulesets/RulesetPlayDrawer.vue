<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  Backpack,
  BookOpen,
  Flame,
  LayoutGrid,
  RefreshCw,
  Swords,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { errorMessage } from '@/api/client'
import { mapApi } from '@/api/modules/map'
import { rulesetGameplayApi, type GameplayResponse, type JsonRecord } from '@/api/modules/rulesetGameplay'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import CampaignOverviewCard from './CampaignOverviewCard.vue'
import { campaignShouldOpenCombat, type CampaignMapSummary } from './campaign/campaignSupport'
import GameplayDeclarativeNode from './GameplayDeclarativeNode.vue'
import ActionBarSurfaces from '@/features/views/game/ActionBarSurfaces.vue'
import RestAndAdvancementPanel from './RestAndAdvancementPanel.vue'
import SceneCard from './SceneCard.vue'
import { resolveRulesetUi } from './uiRegistry'
import { intentId } from '@/lib/intentId'
import type { RulesetGameplayScene, RulesetPendingDecision } from '@/features/rulesets/contracts/playContract'

const props = withDefaults(defineProps<{
  open: boolean
  gameKey: string
  ruleId?: string
  players: PlayerSeat[]
  activeUserId: string
  initialTab?: 'panels' | 'combat' | 'field' | 'campaign' | 'rest'
  isGm?: boolean
  runId?: string
  sceneName?: string
  worldName?: string
}>(), {
  ruleId: '',
  initialTab: 'combat',
  isGm: undefined,
  runId: '',
  sceneName: '',
  worldName: '',
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  refresh: []
  'gameplay-updated': [gameplay: JsonRecord | null]
  'open-fullscreen': []
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const router = useRouter()

const activeTab = ref<'panels' | 'combat' | 'field' | 'campaign' | 'rest'>('combat')
const loading = ref(false)
const busy = ref(false)
const gameplayRes = ref<GameplayResponse | null>(null)
const loadNotice = ref('')
const fieldRefreshKey = ref(0)
const mapSummary = ref<CampaignMapSummary | null>(null)
const lastActionNotice = ref('')

const gameplay = computed<JsonRecord>(() => {
  const res = gameplayRes.value
  if (!res) return {}
  return ((res.gameplay && typeof res.gameplay === 'object' ? res.gameplay : res) as JsonRecord)
})
const stateVersion = computed(() => Number(gameplay.value.state_version ?? 0))

const actionRows = computed<JsonRecord[]>(() => {
  const raw = gameplayRes.value?.available_actions || gameplay.value.available_actions
  return Array.isArray(raw) ? (raw as JsonRecord[]) : []
})

function gameplayPayload(): JsonRecord {
  // Pass the fresh available_actions alongside the gameplay projection so the
  // parent can replace its derived action list instead of keeping stale ones.
  return { ...gameplay.value, available_actions: actionRows.value }
}

const combat = computed<JsonRecord | null>(() => {
  const c = gameplay.value.combat || gameplayRes.value?.combat
  return c && typeof c === 'object' ? (c as JsonRecord) : null
})
const combatActive = computed(() => String(combat.value?.status || '') === 'active')

// Server-declared runtime identity from the gameplay projection (`ruleset_runtime.id`),
// falling back to the game's rule id; generic shell resolves ruleset UI through the registry.
const rulesetRuntimeId = computed(() => {
  const runtime = gameplayRes.value?.ruleset_runtime as { id?: string } | undefined
  return runtime?.id ? String(runtime.id) : ''
})
const rulesetUi = computed(() => resolveRulesetUi(rulesetRuntimeId.value, props.ruleId))
const combatStage = computed(() => rulesetUi.value?.combatStage || null)
const encounterPrep = computed(() => rulesetUi.value?.encounterPrep || null)
const fieldPanel = computed(() => rulesetUi.value?.fieldPanel || null)
function onFieldNavigate(target: 'campaign' | 'combat'): void {
  activeTab.value = target
}

const openScene = computed<RulesetGameplayScene | null>(() => {
  const s = gameplay.value.scene
  return s && typeof s === 'object' && 'occurrence_id' in s ? (s as unknown as RulesetGameplayScene) : null
})

const panels = computed<JsonRecord[]>(() => {
  const raw = gameplay.value.panels || gameplayRes.value?.panels
  return Array.isArray(raw)
    ? (raw.filter(n => n && typeof n === 'object' && typeof (n as JsonRecord).component === 'string') as JsonRecord[])
    : []
})

const campaignData = computed<JsonRecord | null>(() => {
  const c = gameplay.value.campaign || gameplayRes.value?.campaign
  return c && typeof c === 'object' ? (c as JsonRecord) : null
})

const effectiveIsGm = computed(() => {
  if (typeof props.isGm === 'boolean') return props.isGm
  return Boolean(
    Array.isArray(gameplay.value.encounter_presets)
    || Array.isArray(combat.value?.condition_catalog)
    || actionRows.value.some(a => ['combat.start', 'combat.end', 'session_zero.propose', 'automation.set'].includes(String(a.type || ''))),
  )
})

const encounterPending = computed(() => (
  (gameplay.value.encounter_request as JsonRecord | undefined)?.status === 'pending'
))

async function loadMap(): Promise<void> {
  if (!props.gameKey) return
  try {
    mapSummary.value = await mapApi.fetchMap(props.gameKey)
  } catch {
    mapSummary.value = null
  }
}

async function loadAll(): Promise<void> {
  if (!props.gameKey) return
  loading.value = true
  loadNotice.value = ''
  lastActionNotice.value = ''
  try {
    gameplayRes.value = await rulesetGameplayApi.availableActions(props.gameKey)
    emit('gameplay-updated', gameplayPayload())
    fieldRefreshKey.value += 1
    void loadMap()
  } catch (err) {
    loadNotice.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

function openMap(): void {
  emit('update:open', false)
  void router.push({ name: 'map', query: { game: props.gameKey } })
}

async function submitEnvelope(payload: JsonRecord): Promise<void> {
  if (!props.gameKey || busy.value) return
  busy.value = true
  try {
    const res = await rulesetGameplayApi.submitIntent(props.gameKey, {
      intent_id: intentId(),
      expected_version: stateVersion.value,
      ...payload,
    })
    if (res?.ok === false) {
      toast.error(String(res.error || t('requestFailed')))
      return
    }
    gameplayRes.value = res
    lastActionNotice.value = String(payload.type || '')
    emit('gameplay-updated', gameplayPayload())
    fieldRefreshKey.value += 1
    emit('refresh')
    if (
      ['tutorial.choose', 'party_decision.resolve'].includes(String(payload.type || ''))
      && campaignShouldOpenCombat(gameplay.value.campaign)
    ) {
      activeTab.value = 'combat'
    }
  } catch (err) {
    toast.error(errorMessage(err))
    await loadAll()
  } finally {
    busy.value = false
  }
}

async function resolveCombatDecision(dec: RulesetPendingDecision, option: string, extra: JsonRecord = {}): Promise<void> {
  if (!props.gameKey || busy.value) return
  const decisionId = String(dec.decision_id || dec.id || '')
  if (!decisionId) return
  busy.value = true
  try {
    const res = await rulesetGameplayApi.resolveDecision(props.gameKey, decisionId, {
      type: 'decision.resolve',
      decision_id: decisionId,
      intent_id: intentId(),
      expected_version: stateVersion.value,
      option,
      ...extra,
    })
    if (res?.ok === false) {
      toast.error(String(res.error || t('requestFailed')))
      await loadAll()
      return
    }
    gameplayRes.value = res
    emit('gameplay-updated', gameplayPayload())
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
    await loadAll()
  } finally {
    busy.value = false
  }
}

watch(() => props.open, (isOpen) => {
  if (isOpen) {
    if (props.initialTab) activeTab.value = props.initialTab
    void loadAll()
  }
})
</script>

<template>
  <DfModal :open="open" :title="t('playRulesetTools')" size="xl" @update:open="emit('update:open', $event)">
    <div class="space-y-4">
      <!-- Tabs + Refresh -->
      <div class="flex items-center justify-between gap-2 pb-3 border-b border-[var(--border-subtle)]">
        <div class="flex flex-nowrap overflow-x-auto df-no-scrollbar sm:flex-wrap gap-1.5 min-w-0 flex-1">
          <button
            v-for="tab in ([
              { id: 'combat', label: t('rulesetTabCombat'), icon: Swords },
              { id: 'field', label: t('rulesetTabField'), icon: Backpack },
              { id: 'panels', label: t('rulesetTabPanels'), icon: LayoutGrid },
              { id: 'campaign', label: t('rulesetTabCampaign'), icon: BookOpen },
              { id: 'rest', label: t('rulesetTabRestAdv'), icon: Flame },
            ] as const)"
            :key="tab.id"
            type="button"
            class="inline-flex shrink-0 whitespace-nowrap items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium cursor-pointer transition-colors"
            :class="activeTab === tab.id ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-border)]' : 'text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)]'"
            @click="activeTab = tab.id"
          >
            <component :is="tab.icon" class="h-3.5 w-3.5" />
            <span>{{ tab.label }}</span>
          </button>
        </div>
        <DfButton size="xs" variant="outline" class="shrink-0" :loading="loading" @click="loadAll">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('refresh') }}</span>
        </DfButton>
      </div>

      <p v-if="loadNotice" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-4 py-3 text-xs text-[var(--text-secondary)]">
        {{ loadNotice }}
      </p>

      <ActionBarSurfaces :game-key="gameKey" @updated="emit('refresh')" />

      <!-- S10 Road Open Scene Card (visible whenever an open road scene exists) -->
      <SceneCard
        v-if="openScene && !combatActive"
        :game-key="gameKey"
        :scene="openScene"
        :is-gm="effectiveIsGm"
        :locations="mapSummary?.locations || []"
        :players="players"
        :run-id="runId"
        :state-version="stateVersion"
        :encounter-pending="encounterPending"
        @started="loadAll(); emit('refresh')"
        @requested="loadAll(); emit('refresh')"
        @resumed="loadAll(); emit('refresh')"
        @revoked="loadAll(); emit('refresh')"
        @replaced="loadAll(); emit('refresh')"
      />

      <!-- TAB 1: Authoritative 2D Grid Combat HUD / Encounter Prep -->
      <template v-if="activeTab === 'combat'">
        <component
          :is="combatStage"
          v-if="combatActive && combatStage"
          :game-key="gameKey"
          :rule-id="ruleId"
          :actor-id="activeUserId"
          :is-gm="effectiveIsGm"
          :gameplay-res="gameplayRes"
          :busy="busy"
          can-fullscreen
          @toggle-fullscreen="emit('update:open', false); emit('open-fullscreen')"
          @submit="submitEnvelope"
          @decide="resolveCombatDecision"
        />
        <component
          :is="encounterPrep"
          v-else-if="encounterPrep"
          :game-key="gameKey"
          :actor-id="activeUserId"
          :is-gm="effectiveIsGm"
          :gameplay-res="gameplayRes"
          :busy="busy"
          @submit="submitEnvelope"
          @navigate="activeTab = 'campaign'"
        />
        <div v-else class="py-10 text-center text-xs text-[var(--text-muted)]">
          {{ t('noData') }}
        </div>
      </template>

      <!-- TAB 2: Out-of-Combat Field Actions -->
      <component
        :is="fieldPanel"
        v-else-if="activeTab === 'field' && fieldPanel"
        :game-key="gameKey"
        :actor-id="activeUserId"
        :is-gm="effectiveIsGm"
        :refresh-key="fieldRefreshKey"
        @refresh="loadAll(); emit('refresh')"
        @navigate="onFieldNavigate"
      />
      <div v-else-if="activeTab === 'field'" class="py-10 text-center text-xs text-[var(--text-muted)]">
        {{ t('noData') }}
      </div>

      <!-- TAB 3: Declarative Ruleset Panels -->
      <div v-else-if="activeTab === 'panels'" class="space-y-3">
        <div v-if="!panels.length" class="py-10 text-center text-xs text-[var(--text-muted)]">
          {{ t('rulesetNoPanels') }}
        </div>
        <div
          v-for="(node, idx) in panels"
          :key="idx"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-4"
        >
          <GameplayDeclarativeNode :node="node" @action="p => submitEnvelope({ ...p.arguments, type: p.name })" />
        </div>
      </div>

      <!-- TAB 4: Interactive Campaign Overview & Session 0 -->
      <div v-else-if="activeTab === 'campaign'" class="space-y-3">
        <CampaignOverviewCard
          v-if="campaignData"
          :campaign="campaignData"
          :is-gm="effectiveIsGm"
          :actions="actionRows"
          :busy="busy"
          :combat-active="combatActive"
          :scene-name="sceneName"
          :world-name="worldName"
          :map="mapSummary"
          :latest-notice="lastActionNotice"
          @submit="submitEnvelope"
          @navigate="activeTab = 'combat'"
          @open-map="openMap"
        />
        <div v-else class="py-10 text-center text-xs text-[var(--text-muted)]">
          {{ t('noData') }}
        </div>
      </div>

      <!-- TAB 5: Rest, Spell Prep, Rituals & Requirements-Driven Advancement -->
      <RestAndAdvancementPanel
        v-else
        :game-key="gameKey"
        :rule-id="ruleId"
        :players="players"
        :active-user-id="activeUserId"
        :is-gm="effectiveIsGm"
        @refresh="loadAll(); emit('refresh')"
      />
    </div>
  </DfModal>
</template>

<style scoped>
</style>
