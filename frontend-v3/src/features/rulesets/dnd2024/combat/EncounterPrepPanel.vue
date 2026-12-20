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
import {
  rulesetGameplayApi,
  type GameplayResponse,
  type JsonRecord,
  type TacticalSceneProjection,
} from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import EncounterEnemyEditorModal, { type DraftEnemy } from './EncounterEnemyEditorModal.vue'
import { localizeCombatTerm } from './combatSupport'
import type { RulesetCombatAction } from './types'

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
const aiProposal = ref<JsonRecord | null>(null)
const aiDraft = ref<DraftEnemy[]>([])
const aiBusy = ref(false)
const aiError = ref('')
const editorOpen = ref(false)
let sceneSeq = 0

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

watch(() => [props.gameKey, props.isGm] as const, () => { void loadActiveScene() }, { immediate: true })
watch(encounterPresets, list => {
  if (!list.some(p => String(p.id || '') === selectedPresetId.value)) {
    selectedPresetId.value = String(list[0]?.id || '')
  }
}, { immediate: true })

function buildDraftEnemies(proposal: JsonRecord): DraftEnemy[] {
  const list = Array.isArray(proposal.enemies) ? (proposal.enemies as JsonRecord[]) : []
  return list.map((e, idx) => ({
    id: String(e.id || `enemy-${idx + 1}`),
    name: String(e.name || `Enemy ${idx + 1}`),
    hp: Number(e.hp || 10),
    armor_class: Number(e.armor_class || 12),
    speed: Number(e.speed || 30),
    position: Number(e.position || 25),
    initiative_modifier: Number(e.initiative_modifier || 0),
    ...(e.challenge_rating !== undefined && e.challenge_rating !== null && e.challenge_rating !== ''
      ? { challenge_rating: e.challenge_rating as string | number }
      : {}),
    ...(e.cr !== undefined && e.cr !== null && e.cr !== ''
      ? { cr: e.cr as string | number }
      : {}),
    ...(typeof e.monster_ref === 'string' && e.monster_ref.trim()
      ? { monster_ref: e.monster_ref.trim() }
      : {}),
    raw: { ...e },
    attacks: Array.isArray(e.attacks)
      ? (e.attacks as JsonRecord[]).map((a, ai) => ({
          id: String(a.id || `attack-${ai + 1}`),
          name: String(a.name || ''),
          attack_bonus: Number(a.attack_bonus || 0),
          damage: String(a.damage || '1d6'),
          range: Number(a.range || 5),
          long_range: Number(a.long_range || a.range || 5),
        }))
      : [],
    selected: true,
    quantity: 1,
  }))
}

function expandDraftEnemies(draft: DraftEnemy[]): JsonRecord[] {
  const expanded: JsonRecord[] = []
  const used = new Set<string>()
  const claimId = (base: string) => {
    let candidate = base
    let suffix = 2
    while (used.has(candidate)) candidate = `${base}-${suffix++}`
    used.add(candidate)
    return candidate
  }
  for (const enemy of draft) {
    if (!enemy.selected) continue
    const qty = Math.max(1, Math.floor(Number(enemy.quantity) || 1))
    for (let i = 0; i < qty; i += 1) {
      const base = enemy.raw ? { ...enemy.raw } : {}
      expanded.push({
        ...base,
        id: claimId(enemy.id || `enemy-${expanded.length + 1}`),
        name: enemy.name,
        hp: enemy.hp,
        armor_class: enemy.armor_class,
        speed: enemy.speed,
        position: enemy.position,
        initiative_modifier: enemy.initiative_modifier,
        ...(enemy.challenge_rating !== undefined ? { challenge_rating: enemy.challenge_rating } : {}),
        ...(enemy.cr !== undefined ? { cr: enemy.cr } : {}),
        ...(enemy.monster_ref ? { monster_ref: enemy.monster_ref } : {}),
        attacks: enemy.attacks.map(a => ({ ...a })),
      })
    }
  }
  return expanded
}

const aiSummary = computed(() => {
  const map = new Map<string, number>()
  for (const e of aiDraft.value) {
    if (!e.selected) continue
    const key = e.name.trim() || '?'
    map.set(key, (map.get(key) || 0) + Math.max(1, Math.floor(Number(e.quantity) || 1)))
  }
  return [...map].map(([name, quantity]) => ({ name, quantity }))
})

async function planAiEncounter(): Promise<void> {
  if (!props.gameKey || aiBusy.value) return
  aiBusy.value = true
  aiError.value = ''
  try {
    const res = await rulesetGameplayApi.planTemporaryEncounter(props.gameKey)
    const enc = (res.encounter && typeof res.encounter === 'object' ? res.encounter : null) as JsonRecord | null
    if (enc) {
      aiProposal.value = enc
      aiDraft.value = buildDraftEnemies(enc)
    } else {
      aiError.value = String(res.error || t('encounterAiFailed'))
    }
  } catch (err) {
    aiError.value = errorMessage(err)
  } finally {
    aiBusy.value = false
  }
}

async function resolveGridLaunchOptions(): Promise<{ position_mode?: 'grid'; scene_ref?: string }> {
  if (!useGridCombat.value) return {}
  if (gridSceneStatus.value.ready) return { position_mode: 'grid' }
  if (!props.gameKey) return {}
  mapPrepBusy.value = true
  try {
    const prep = await rulesetGameplayApi.prepareEncounterMap(props.gameKey)
    if (prep?.scene_id) return { scene_ref: prep.scene_id, position_mode: 'grid' }
  } catch (err) {
    toast.warning(errorMessage(err))
  } finally {
    mapPrepBusy.value = false
  }
  return {}
}

async function startPreset(): Promise<void> {
  if (!selectedPreset.value || mapPrepBusy.value) return
  const startAct = action('combat.start')
  const gridOpts = await resolveGridLaunchOptions()
  const payload: JsonRecord = {
    type: 'combat.start',
    encounter_preset_id: selectedPreset.value.id,
    ...(startAct?.encounter_instance_id ? { encounter_instance_id: startAct.encounter_instance_id } : {}),
    enemies: selectedPreset.value.enemies,
    ...(sandboxFlow.value ? { mode: 'sandbox' } : {}),
    ...gridOpts,
  }
  emit('submit', payload)
}

async function confirmWildernessEncounter(): Promise<void> {
  if (!encounterRequest.value || !narrativeRoster.value.length || mapPrepBusy.value) return
  const gridOpts = await resolveGridLaunchOptions()
  const payload: JsonRecord = {
    type: 'combat.start',
    mode: 'sandbox',
    enemies: narrativeRoster.value,
    ...(encounterRequest.value.encounter_instance_id
      ? { encounter_instance_id: encounterRequest.value.encounter_instance_id }
      : {}),
    ...gridOpts,
  }
  emit('submit', payload)
}

async function confirmAiEncounter(): Promise<void> {
  if (mapPrepBusy.value) return
  const enemies = expandDraftEnemies(aiDraft.value)
  if (!enemies.length) return
  const gridOpts = await resolveGridLaunchOptions()
  emit('submit', {
    type: 'combat.start',
    mode: 'sandbox',
    temporary_encounter: true,
    enemies,
    ...gridOpts,
  })
  aiProposal.value = null
  aiDraft.value = []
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
          <DfButton size="xs" variant="primary" :disabled="busy || mapPrepBusy || !aiSummary.length" :loading="busy || mapPrepBusy" @click="confirmAiEncounter">
            <Swords class="h-3.5 w-3.5" />
            <span>{{ t('combatStartAiEncounter') }}</span>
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
