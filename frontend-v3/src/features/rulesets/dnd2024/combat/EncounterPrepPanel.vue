<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  CheckCircle2,
  Clock,
  Grid2x2,
  Pencil,
  Play,
  Sparkles,
  Swords,
  X,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { errorMessage } from '@/api/client'
import { catalogApi } from '@/api/modules/catalog'
import { gamesApi } from '@/api/endpoints'
import {
  rulesetGameplayApi,
  type GameplayResponse,
  type JsonRecord,
  type TacticalSceneProjection,
} from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import EncounterEnemyEditorModal from './EncounterEnemyEditorModal.vue'
import EncounterSurpriseSection, { type SurpriseTargetOption } from './EncounterSurpriseSection.vue'
import { buildDraftEnemies, expandDraftEnemies } from './encounterDraftHelper'
import { useEncounterAiProposal } from './useEncounterAiProposal'
import { localizeCombatTerm } from './combatSupport'
import type { RulesetCombatAction } from '@/features/rulesets/contracts/playContract'

const props = withDefaults(defineProps<{
  gameKey: string
  actorId: string
  isGm?: boolean
  gameplayRes: GameplayResponse | null
  busy?: boolean
}>(), {
  isGm: false,
  busy: false,
})

const emit = defineEmits<{
  submit: [payload: JsonRecord]
  navigate: [target: 'campaign']
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const selectedPresetId = ref('')
const useGridCombat = ref(true)
const mapPrepBusy = ref(false)
const activeScene = ref<TacticalSceneProjection | null>(null)
const editorOpen = ref(false)
const surpriseActorIds = ref<string[]>([])
const surpriseReason = ref('')
const surprisePlayers = ref<Array<{ uid: string; name: string }>>([])
const surpriseCompanions = ref<Array<{ id: string; name: string }>>([])
let sceneSeq = 0
let rosterSeq = 0

const { aiProposal, aiDraft, aiBusy, aiSceneBusy, aiError, aiSummary, planAiEncounter, confirmAiEncounter } = useEncounterAiProposal({
  gameKey: () => props.gameKey,
  useGridCombat,
  mapBusy: mapPrepBusy,
  players: surprisePlayers,
  companions: surpriseCompanions,
  ensureRoster: loadSurpriseRoster,
  attachSurprise,
  resetSurprise,
  submit: payload => emit('submit', payload),
})

const gameplay = computed<JsonRecord>(() => {
  const res = props.gameplayRes
  if (!res) return {}
  return ((res.gameplay && typeof res.gameplay === 'object' ? res.gameplay : res) as JsonRecord)
})
const combat = computed<JsonRecord | null>(() => {
  const c = gameplay.value.combat || props.gameplayRes?.combat
  return c && typeof c === 'object' ? (c as JsonRecord) : null
})
const combatStatus = computed(() => String(combat.value?.status || ''))
const actions = computed<RulesetCombatAction[]>(() => {
  const raw = props.gameplayRes?.available_actions || gameplay.value.available_actions
  return Array.isArray(raw) ? (raw as RulesetCombatAction[]) : []
})
const action = (type: string) => actions.value.find(a => a.type === type) || null

const encounterPresets = computed<JsonRecord[]>(() => (
  Array.isArray(gameplay.value.encounter_presets) ? (gameplay.value.encounter_presets as JsonRecord[]) : []
))
const selectedPreset = computed(() => (
  encounterPresets.value.find(p => String(p.id || '') === selectedPresetId.value) || null
))

const encounterRequest = computed<JsonRecord | null>(() => (
  gameplay.value.encounter_request && typeof gameplay.value.encounter_request === 'object'
    ? (gameplay.value.encounter_request as JsonRecord)
    : null
))
const narrativePending = computed(() => encounterRequest.value?.status === 'pending')
const narrativeRoster = computed<JsonRecord[]>(() => (
  props.isGm && narrativePending.value && Array.isArray(encounterRequest.value?.enemies)
    ? (encounterRequest.value.enemies as JsonRecord[])
    : []
))
const narrativeRosterSummary = computed(() => {
  const counts = new Map<string, number>()
  for (const enemy of narrativeRoster.value) {
    const name = String(enemy.name || enemy.monster_ref || enemy.id || '?').trim()
    counts.set(name, (counts.get(name) || 0) + 1)
  }
  return [...counts].map(([name, count]) => ({ name, count }))
})

interface ReadinessState {
  required_count?: number
  ready_count?: number
  all_ready?: boolean
  ready_player_ids?: string[]
  players?: Array<{ player_id: string; name: string; ready: boolean }>
}
const readiness = computed<ReadinessState | null>(() => (
  encounterRequest.value?.readiness && typeof encounterRequest.value.readiness === 'object'
    ? (encounterRequest.value.readiness as ReadinessState)
    : null
))
const readyAction = computed(() => action('encounter.ready'))
const unreadyAction = computed(() => action('encounter.unready'))
const dismissAction = computed(() => action('encounter.dismiss'))
const isReady = computed(() => Boolean(readiness.value?.ready_player_ids?.includes(props.actorId)))

const encounterMode = computed(() => String((gameplay.value.encounter_access as JsonRecord | undefined)?.mode || ''))
const sandboxFlow = computed(() => encounterMode.value !== 'story')

const gridSceneStatus = computed(() => {
  const scene = activeScene.value
  if (!scene) return { ready: false, reason: 'missing' as const, name: '', cols: 0, rows: 0, boundTokens: 0 }
  const name = scene.display_name || scene.canonical_id
  if (scene.grid?.type !== 'square') return { ready: false, reason: 'notSquare' as const, name, cols: 0, rows: 0, boundTokens: 0 }
  const size = Number(scene.grid.size) || 0
  const cols = size > 0 ? Math.floor(Number(scene.dimensions?.width || 0) / size) : 0
  const rows = size > 0 ? Math.floor(Number(scene.dimensions?.height || 0) / size) : 0
  if (cols <= 0 || rows <= 0) return { ready: false, reason: 'noCells' as const, name, cols: 0, rows: 0, boundTokens: 0 }
  const boundTokens = Object.values(scene.placeables?.tokens || {}).filter(tok => Boolean(tok.actor_ref?.id)).length
  return { ready: true, reason: 'ready' as const, name, cols, rows, boundTokens }
})

async function loadActiveScene(): Promise<void> {
  if (!props.isGm || !props.gameKey) {
    activeScene.value = null
    return
  }
  const seq = ++sceneSeq
  try {
    const res = await rulesetGameplayApi.fetchActiveTacticalScene(props.gameKey)
    if (seq !== sceneSeq) return
    activeScene.value = res?.scene || null
  } catch {
    if (seq === sceneSeq) {
      activeScene.value = null
    }
  }
}

watch(() => [props.gameKey, props.isGm] as const, () => {
  void loadActiveScene()
  void loadSurpriseRoster()
}, { immediate: true })
watch(encounterPresets, list => {
  if (!list.some(p => String(p.id || '') === selectedPresetId.value)) {
    selectedPresetId.value = String(list[0]?.id || '')
  }
}, { immediate: true })

async function loadSurpriseRoster(): Promise<boolean> {
  if (!props.isGm || !props.gameKey) {
    surprisePlayers.value = []
    surpriseCompanions.value = []
    return false
  }
  const seq = ++rosterSeq
  try {
    const res = await gamesApi.characters(props.gameKey)
    if (seq !== rosterSeq) return false
    surprisePlayers.value = (res.players || []).map(p => ({
      uid: String(p.user_id),
      name: String(p.character_name || p.user_id),
    }))
    surpriseCompanions.value = (res.companions || [])
      .map(c => ({ id: String(c.id || ''), name: String(c.name || c.id || '') }))
      .filter(c => c.id)
    return true
  } catch {
    if (seq === rosterSeq) {
      surprisePlayers.value = []
      surpriseCompanions.value = []
    }
    return false
  }
}

const surpriseTargets = computed<SurpriseTargetOption[]>(() => {
  const rows: SurpriseTargetOption[] = []
  const seen = new Set<string>()
  const add = (id: string, label: string) => {
    if (!id || id === 'enemy:undefined' || seen.has(id)) return
    seen.add(id)
    rows.push({ id, label })
  }
  for (const player of surprisePlayers.value) add(`player:${player.uid}`, player.name)
  const presetEnemies = Array.isArray(selectedPreset.value?.enemies) ? (selectedPreset.value?.enemies as JsonRecord[]) : []
  for (const enemy of presetEnemies) {
    if (enemy.id) add(`enemy:${String(enemy.id)}`, String(enemy.name || enemy.id))
  }
  for (const enemy of narrativeRoster.value) {
    if (enemy.id) add(`enemy:${String(enemy.id)}`, String(enemy.name || enemy.id))
  }
  for (const enemy of expandDraftEnemies(aiDraft.value)) {
    if (enemy.id) add(`enemy:${String(enemy.id)}`, String(enemy.name || enemy.id))
  }
  return rows
})

watch(surpriseTargets, list => {
  const valid = new Set(list.map(item => item.id))
  const filtered = surpriseActorIds.value.filter(id => valid.has(id))
  if (filtered.length !== surpriseActorIds.value.length) {
    surpriseActorIds.value = filtered
  }
})

function resetSurprise(): void {
  surpriseActorIds.value = []
  surpriseReason.value = ''
}

function attachSurprise(payload: JsonRecord): boolean {
  if (!surpriseActorIds.value.length) return true
  const reason = surpriseReason.value.trim()
  if (!reason) {
    toast.warning(t('combatSurpriseReasonRequired'))
    return false
  }
  payload.surprise = { actor_ids: [...surpriseActorIds.value], reason }
  return true
}

function activeSceneHasEnemies(enemies?: JsonRecord[]): boolean {
  const scene = activeScene.value
  if (!scene || !enemies?.length) return true
  const boundEnemyIds = new Set(
    Object.values(scene.placeables?.tokens || {})
      .filter(tok => tok.actor_ref?.kind === 'enemy' && tok.actor_ref?.id)
      .map(tok => String(tok.actor_ref!.id)),
  )
  return enemies.every(enemy => {
    const eid = String(enemy.id || '')
    return !eid || boundEnemyIds.has(eid)
  })
}

async function generateProceduralFallback(enemies?: JsonRecord[], title?: string): Promise<{ position_mode?: 'grid'; scene_ref?: string }> {
  if (!enemies?.length) return {}
  try {
    const proc = await catalogApi.generateProceduralTacticalScene(props.gameKey, { ...(title ? { title } : {}), enemies, activate: false })
    if (proc?.scene_id) return { scene_ref: proc.scene_id, position_mode: 'grid' }
  } catch (err) {
    toast.warning(errorMessage(err))
  }
  return {}
}

async function resolveGridLaunchOptions(
  enemies?: JsonRecord[],
  title?: string,
): Promise<{ position_mode?: 'grid'; scene_ref?: string }> {
  if (!useGridCombat.value) return {}
  if (gridSceneStatus.value.ready && activeSceneHasEnemies(enemies)) return { position_mode: 'grid' }
  if (!props.gameKey) return {}
  mapPrepBusy.value = true
  try {
    if (narrativePending.value) {
      try {
        const prep = await rulesetGameplayApi.prepareEncounterMap(props.gameKey, { allowProcedural: true })
        if (prep?.scene_id) return { scene_ref: prep.scene_id, position_mode: 'grid' }
      } catch { /* fall back to procedural below */ }
    }
    return await generateProceduralFallback(enemies, title)
  } finally {
    mapPrepBusy.value = false
  }
}

async function startPreset(): Promise<void> {
  if (!selectedPreset.value || mapPrepBusy.value) return
  const startAct = action('combat.start')
  const presetEnemies = Array.isArray(selectedPreset.value.enemies) ? (selectedPreset.value.enemies as JsonRecord[]) : []
  const payload: JsonRecord = {
    type: 'combat.start',
    encounter_preset_id: selectedPreset.value.id,
    ...(startAct?.encounter_instance_id ? { encounter_instance_id: startAct.encounter_instance_id } : {}),
    enemies: selectedPreset.value.enemies,
    ...(sandboxFlow.value ? { mode: 'sandbox' } : {}),
  }
  if (!attachSurprise(payload)) return
  const gridOpts = await resolveGridLaunchOptions(presetEnemies, String(selectedPreset.value.name || ''))
  emit('submit', { ...payload, ...gridOpts })
  resetSurprise()
}

async function confirmWildernessEncounter(): Promise<void> {
  if (!encounterRequest.value || !narrativeRoster.value.length || mapPrepBusy.value) return
  const payload: JsonRecord = {
    type: 'combat.start',
    mode: 'sandbox',
    enemies: narrativeRoster.value,
    ...(encounterRequest.value.encounter_instance_id
      ? { encounter_instance_id: encounterRequest.value.encounter_instance_id }
      : {}),
  }
  if (!attachSurprise(payload)) return
  const gridOpts = await resolveGridLaunchOptions(narrativeRoster.value)
  emit('submit', { ...payload, ...gridOpts })
  resetSurprise()
}

function toggleReady(): void {
  const act = isReady.value ? unreadyAction.value : readyAction.value
  if (act) emit('submit', { type: act.type })
}
</script>

<template>
  <div class="space-y-4" data-testid="encounter-prep-panel">
    <!-- Wilderness / Narrative Pending Encounter -->
    <section v-if="narrativeRoster.length" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-4 space-y-2.5">
      <div class="flex items-center justify-between gap-2">
        <strong class="text-xs text-[var(--accent-strong)]">{{ t('combatNarrativePending') }}</strong>
        <DfButton v-if="isGm && dismissAction" size="xs" variant="ghost" :loading="busy" data-testid="encounter-dismiss" @click="emit('submit', { type: 'encounter.dismiss' })">
          <X class="h-3.5 w-3.5" />
          <span>{{ t('combatDismissEncounter') }}</span>
        </DfButton>
      </div>
      <div class="flex flex-wrap gap-1.5">
        <span v-for="line in narrativeRosterSummary" :key="line.name" class="px-2.5 py-1 rounded-lg bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-xs">
          {{ line.count }} × {{ line.name }}
        </span>
      </div>
      <DfButton
        size="xs"
        variant="primary"
        :disabled="busy || (readiness?.required_count ? !readiness.all_ready : false)"
        :loading="busy"
        @click="confirmWildernessEncounter"
      >
        <Swords class="h-3.5 w-3.5" />
        <span>{{ t('encounterWildernessStart') }}</span>
      </DfButton>
    </section>

    <!-- Multiplayer Party Readiness Vote -->
    <section v-if="readiness?.required_count" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-2.5" aria-live="polite">
      <div class="flex items-center justify-between text-xs">
        <strong class="text-[var(--text-primary)]">{{ t('encounterPartyReady') }}</strong>
        <span class="font-mono text-[var(--accent-strong)]">{{ readiness.ready_count ?? 0 }}/{{ readiness.required_count }}</span>
      </div>
      <ul class="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
        <li
          v-for="player in readiness.players || []"
          :key="player.player_id"
          class="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-xs"
        >
          <span class="inline-flex items-center gap-1.5 truncate">
            <CheckCircle2 v-if="player.ready" class="h-3.5 w-3.5 text-[var(--success)]" />
            <Clock v-else class="h-3.5 w-3.5 text-[var(--text-muted)]" />
            <span class="truncate">{{ player.name }}</span>
          </span>
          <span class="text-[11px]" :class="player.ready ? 'text-[var(--success)]' : 'text-[var(--text-muted)]'">
            {{ player.ready ? t('encounterReadyStatus') : t('encounterWaitingStatus') }}
          </span>
        </li>
      </ul>
      <DfButton v-if="!isGm && (readyAction || unreadyAction)" size="xs" :variant="isReady ? 'outline' : 'primary'" :loading="busy" @click="toggleReady">
        {{ isReady ? t('encounterCancelReady') : t('encounterMarkReady') }}
      </DfButton>
    </section>

    <!-- Grid Combat Mode Toggle (GM) -->
    <section v-if="isGm" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 flex flex-wrap items-center justify-between gap-2.5" data-testid="encounter-grid-option">
      <div class="space-y-0.5 text-xs">
        <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
          <Grid2x2 class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('encounterGridToggle') }}</span>
        </div>
        <p class="text-[11px] text-[var(--text-muted)]">
          <template v-if="gridSceneStatus.ready">
            {{ t('encounterGridReady', { name: gridSceneStatus.name, cols: gridSceneStatus.cols, rows: gridSceneStatus.rows, tokens: gridSceneStatus.boundTokens }) }}
          </template>
          <template v-else>{{ t('encounterGridAutoPrepare') }}</template>
        </p>
      </div>
      <DfSwitch v-model="useGridCombat" :disabled="busy || mapPrepBusy" />
    </section>

    <!-- Surprise Initiative Declaration (GM) -->
    <EncounterSurpriseSection
      v-if="isGm"
      v-model:actor-ids="surpriseActorIds"
      v-model:reason="surpriseReason"
      :targets="surpriseTargets"
      :disabled="busy || mapPrepBusy"
    />

    <!-- Preset Encounter Picker -->
    <section v-if="isGm && encounterPresets.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-2.5">
      <div class="text-xs font-semibold text-[var(--text-primary)]">{{ t('combatPresetEncounter') }}</div>
      <div class="flex flex-wrap items-center gap-2">
        <select
          v-model="selectedPresetId"
          class="flex-1 min-w-[200px] h-9 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs text-[var(--text-primary)]"
        >
          <option v-for="preset in encounterPresets" :key="String(preset.id)" :value="String(preset.id)">
            {{ preset.name || preset.id }}{{ preset.difficulty ? ` · ${localizeCombatTerm(preset.difficulty, t)}` : '' }}
          </option>
        </select>
        <DfButton size="sm" variant="primary" :disabled="busy || mapPrepBusy || !selectedPreset" :loading="busy || mapPrepBusy" @click="startPreset">
          <Play class="h-3.5 w-3.5" />
          <span>{{ t('combatStartPreset') }}</span>
        </DfButton>
      </div>
      <p v-if="selectedPreset?.description" class="text-xs text-[var(--text-secondary)]">
        {{ selectedPreset.description }}
      </p>
    </section>

    <!-- AI Temporary Encounter Proposal & Draft Editor -->
    <section v-if="isGm" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
      <p v-if="aiError" class="text-xs text-[var(--danger)]" role="alert">{{ aiError }}</p>
      <template v-if="aiProposal">
        <div class="space-y-1">
          <span class="text-[11px] font-semibold text-[var(--accent-strong)]">{{ t('encounterAiPreviewTag') }}</span>
          <h4 class="text-sm font-bold text-[var(--text-primary)]">{{ aiProposal.title }}</h4>
          <p v-if="aiProposal.description" class="text-xs text-[var(--text-secondary)]">{{ aiProposal.description }}</p>
        </div>
        <div class="flex flex-wrap gap-1.5">
          <span v-for="entry in aiSummary" :key="entry.name" class="px-2.5 py-1 rounded-lg bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-xs">
            {{ entry.name }} ×{{ entry.quantity }}
          </span>
        </div>
        <div class="flex flex-wrap gap-2">
          <DfButton size="xs" variant="outline" @click="editorOpen = true">
            <Pencil class="h-3.5 w-3.5" />
            <span>{{ t('encounterEditEnemies') }}</span>
          </DfButton>
          <DfButton size="xs" variant="outline" :loading="aiBusy" @click="planAiEncounter">
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('encounterAiRegenerate') }}</span>
          </DfButton>
          <DfButton size="xs" variant="primary" :disabled="busy || mapPrepBusy || aiSceneBusy || !aiSummary.length" :loading="busy || mapPrepBusy || aiSceneBusy" @click="confirmAiEncounter">
            <Swords class="h-3.5 w-3.5" />
            <span>{{ aiSceneBusy ? t('encounterAiBuildingScene') : t('combatStartAiEncounter') }}</span>
          </DfButton>
          <DfButton size="xs" variant="ghost" @click="aiProposal = null; aiDraft = []">
            {{ t('cancel') }}
          </DfButton>
        </div>
      </template>
      <template v-else>
        <p class="text-xs text-[var(--text-secondary)]">
          {{ combatStatus === 'ended' ? t('combatEndedBanner') : t('rulesetCombatEmpty') }}
        </p>
        <div class="flex flex-wrap gap-2">
          <DfButton size="sm" variant="outline" :loading="aiBusy" @click="planAiEncounter">
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('rulesetPlanEncounter') }}</span>
          </DfButton>
          <DfButton v-if="combatStatus === 'ended'" size="sm" variant="ghost" @click="emit('navigate', 'campaign')">
            {{ t('encounterReturnToAdventure') }}
          </DfButton>
        </div>
      </template>
    </section>

    <EncounterEnemyEditorModal
      v-model:open="editorOpen"
      :draft="aiDraft"
      @save="next => { aiDraft = next; editorOpen = false }"
      @restore="() => { if (aiProposal) aiDraft = buildDraftEnemies(aiProposal) }"
    />
  </div>
</template>

<style scoped>
</style>
