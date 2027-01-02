<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  Eye,
  Flame,
  FolderPlus,
  Grid3x3,
  Layers,
  Map as MapIcon,
  Pencil,
  Redo2,
  Ruler,
  SlidersHorizontal,
  Swords,
  Trash2,
  Undo2,
  Upload,
  UserPlus,
  Zap,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { errorMessage } from '@/api/client'
import { catalogApi } from '@/api/modules/catalog'
import type { TacticalSceneProjection } from '@/api/types'
import CreateSceneDialog from '@/features/tactical-scene/CreateSceneDialog.vue'
import TacticalAiBackdropButton from '@/features/tactical-scene/TacticalAiBackdropButton.vue'
import TacticalBackdropButton from '@/features/tactical-scene/TacticalBackdropButton.vue'
import TacticalImportModal from '@/features/tactical-scene/TacticalImportModal.vue'
import TacticalPlaceableInspector, { type SelectedPlaceableKind } from '@/features/tactical-scene/TacticalPlaceableInspector.vue'
import TokenBindDialog from '@/features/tactical-scene/TokenBindDialog.vue'
import TacticalBoardCanvas from '@/features/tactical-scene/TacticalBoardCanvas.vue'
import TacticalTurnTracker from '@/features/tactical-scene/TacticalTurnTracker.vue'
import TacticalSceneProposalButton from '@/features/tactical-scene/TacticalSceneProposalButton.vue'
import TacticalProceduralMapButton from '@/features/tactical-scene/TacticalProceduralMapButton.vue'
import { useTacticalBoardAssets } from '@/features/tactical-scene/useTacticalBoardAssets'
import { cellSizeOf, gridSummaryOf } from '@/features/tactical-scene/tacticalBoardGeometry'
import { resolveDefaultBattlemap } from '@/features/rulesets/uiRegistry'
import {
  mergeLightPatch,
  mergeWallPatch,
  nextDoorToggleState,
} from '@/features/tactical-scene/tacticalDocument'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  scene: TacticalSceneProjection | null
  scenes?: TacticalSceneProjection[]
  gameKey?: string
  ruleId?: string
  sceneName?: string
  revision?: number
  loading?: boolean
  creating?: boolean
  canUndo?: boolean
  canRedo?: boolean
  managedByParent?: boolean
  isGm?: boolean; showManualTurn?: boolean; showEncounterCr?: boolean; activeUserId?: string
}>(), {
  scenes: () => [],
  gameKey: '',
  revision: undefined,
  loading: false,
  creating: false,
  canUndo: false,
  canRedo: false,
  managedByParent: false,
  isGm: false, showManualTurn: false, showEncounterCr: false, activeUserId: '',
})

const emit = defineEmits<{
  'quick-battle': []
  'select-scene': [sceneId: string]
  'import-scene': [file: File]
  'delete-scene': [sceneId: string]
  'move-token': [tokenId: string, x: number, y: number]
  'update-token': [tokenId: string, patch: Record<string, unknown>]
  'add-token': [payload: { name: string; disposition: 'friendly' | 'neutral' | 'hostile' }]
  'delete-token': [tokenId: string]
  'add-wall': [payload: {
    endpoints: { x0: number; y0: number; x1: number; y1: number }
    door?: number
    door_state?: number
    restrictions?: { move: number; sight: number; sound: number; light: number }
  }]
  'update-wall': [wallId: string, patch: Record<string, unknown>]
  'delete-wall': [wallId: string]
  'toggle-door': [wallId: string]
  'add-light': [payload: { position: { x: number; y: number }; radius: { dim: number; bright: number }; color: string }]
  'update-light': [lightId: string, patch: Record<string, unknown>]
  'delete-light': [lightId: string]
  'update-scene': [patch: Record<string, unknown>]
  'add-encounter': [payload: { name: string; count: number; challenge_rating?: string }]
  'set-turn': [tracker: { active: boolean; order: string[]; current: number; round: number; acted: string[] }]
  'convert-map': []
  'scene-created': [sceneId: string]
  'scene-imported': []
  undo: []
  redo: []
  close: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const defaultBattlemapUrl = computed(() => resolveDefaultBattlemap(props.ruleId))
const gridSummary = computed(() => gridSummaryOf(props.scene, cellSizeOf(props.scene)))

const showGrid = ref(true)
const showLights = ref(true)
const showWalls = ref(true)
const showLabels = ref(true)
const rulerActive = ref(false)
const editMode = ref(false)
const editTool = ref<'select' | 'wall' | 'door' | 'light'>('select')

const selectedKind = ref<SelectedPlaceableKind | null>(null)
const selectedId = ref('')
const inspectorOpen = ref(false)

const addTokenOpen = ref(false)
const newTokenName = ref('')
const newTokenDisp = ref<'friendly' | 'neutral' | 'hostile'>('hostile')
const encounterOpen = ref(false)
const encName = ref('')
const encCount = ref(2)
const encCr = ref('1/2')

const importModalOpen = ref(false)
const createSceneOpen = ref(false)
const bindDialogOpen = ref(false)
const bindTargetToken = ref<Record<string, unknown> | null>(null)
const convertingMap = ref(false)

const selectedItemRaw = computed<Record<string, unknown> | null>(() => {
  if (!selectedKind.value || !selectedId.value || !props.scene) return null
  if (selectedKind.value === 'token') return (props.scene.placeables?.tokens?.[selectedId.value] as unknown as Record<string, unknown>) || null
  if (selectedKind.value === 'wall') return (props.scene.placeables?.walls?.[selectedId.value] as unknown as Record<string, unknown>) || null
  return (props.scene.placeables?.lights?.[selectedId.value] as unknown as Record<string, unknown>) || null
})

watch(() => props.isGm, (gm) => {
  if (!gm) {
    editMode.value = false
    editTool.value = 'select'
  }
})

function selectPlaceable(kind: SelectedPlaceableKind, id: string, openInspector = true) {
  selectedKind.value = kind
  selectedId.value = id
  if (openInspector && props.isGm) inspectorOpen.value = true
}

function clearSelection() {
  selectedKind.value = null
  selectedId.value = ''
  inspectorOpen.value = false
}

async function handleWallUpdate(wallId: string, patch: Record<string, unknown>) {
  if (!props.isGm) return
  if (props.managedByParent) {
    emit('update-wall', wallId, patch)
    return
  }
  if (!props.gameKey || !props.scene) return
  const existing = props.scene.placeables?.walls?.[wallId] as unknown as Record<string, unknown> | undefined
  if (!existing) return
  try {
    await catalogApi.updateTacticalPlaceable(
      props.gameKey,
      props.scene.canonical_id,
      'walls',
      wallId,
      mergeWallPatch(existing, patch),
      props.revision,
    )
    emit('select-scene', props.scene.canonical_id)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleWallDelete(wallId: string) {
  if (!props.isGm) return
  clearSelection()
  if (props.managedByParent) {
    emit('delete-wall', wallId)
    return
  }
  if (!props.gameKey || !props.scene) return
  try {
    await catalogApi.deleteTacticalPlaceable(props.gameKey, props.scene.canonical_id, 'walls', wallId, props.revision)
    emit('select-scene', props.scene.canonical_id)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleDoorToggle(wallId: string, currentDoorState: number) {
  if (!props.isGm) return
  if (props.managedByParent) {
    emit('toggle-door', wallId)
    return
  }
  await handleWallUpdate(wallId, { door_state: nextDoorToggleState(currentDoorState) })
}

async function handleLightUpdate(lightId: string, patch: Record<string, unknown>) {
  if (!props.isGm) return
  if (props.managedByParent) {
    emit('update-light', lightId, patch)
    return
  }
  if (!props.gameKey || !props.scene) return
  const existing = props.scene.placeables?.lights?.[lightId] as unknown as Record<string, unknown> | undefined
  if (!existing) return
  try {
    await catalogApi.updateTacticalPlaceable(
      props.gameKey,
      props.scene.canonical_id,
      'lights',
      lightId,
      mergeLightPatch(existing, patch),
      props.revision,
    )
    emit('select-scene', props.scene.canonical_id)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleLightDelete(lightId: string) {
  if (!props.isGm) return
  clearSelection()
  if (props.managedByParent) {
    emit('delete-light', lightId)
    return
  }
  if (!props.gameKey || !props.scene) return
  try {
    await catalogApi.deleteTacticalPlaceable(props.gameKey, props.scene.canonical_id, 'lights', lightId, props.revision)
    emit('select-scene', props.scene.canonical_id)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleConvertMap() {
  if (!props.isGm) return
  if (props.managedByParent) {
    emit('convert-map')
    return
  }
  if (!props.gameKey || convertingMap.value) return
  convertingMap.value = true
  try {
    const res = await catalogApi.convertMapBackgroundToTacticalScene(props.gameKey)
    toast.success(t('tacticalMapConverted'))
    const id = res.scene_id || res.scene?.canonical_id
    if (id) emit('select-scene', id)
  } catch (err) { toast.error(errorMessage(err)) } finally { convertingMap.value = false }
}

function onSceneCreated(sceneId: string) {
  if (props.managedByParent) emit('scene-created', sceneId)
  else emit('select-scene', sceneId)
}

function onSceneImported() {
  if (props.managedByParent) emit('scene-imported')
  else if (props.scene) emit('select-scene', props.scene.canonical_id)
}

function openBindDialog(token: Record<string, unknown>) {
  if (!props.isGm) return
  bindTargetToken.value = token
  bindDialogOpen.value = true
}

function onTokenBound() {
  if (props.scene) emit('select-scene', props.scene.canonical_id)
}
function submitAddToken() {
  if (!props.isGm || !newTokenName.value.trim()) return
  emit('add-token', { name: newTokenName.value.trim(), disposition: newTokenDisp.value })
  newTokenName.value = ''; addTokenOpen.value = false
}
function submitEncounter() {
  if (!props.isGm || !encName.value.trim()) return
  emit('add-encounter', { name: encName.value.trim(), count: Math.max(1, Number(encCount.value) || 1), ...(props.showEncounterCr ? { challenge_rating: encCr.value.trim() || '1/2' } : {}) })
  encName.value = ''; encounterOpen.value = false
}
const { resolvedBgUrl, tokenPortraits } = useTacticalBoardAssets(
  () => props.scene,
  () => String(props.gameKey || ''),
  () => props.ruleId,
)
</script>

<template>
  <section class="df-hero-frame flex flex-col h-full w-full min-h-0 rounded-2xl bg-[var(--bg-surface-1)] overflow-hidden">
    <!-- Toolbar -->
    <header class="min-h-11 shrink-0 px-3 py-1.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/85 flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2 min-w-0 max-w-full">
        <select
          v-if="(scenes?.length || 0) > 1 && scene"
          :value="scene.canonical_id"
          class="h-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs font-semibold text-[var(--text-primary)] outline-none max-w-[180px]"
          @change="emit('select-scene', ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="s in scenes" :key="s.canonical_id" :value="s.canonical_id">{{ s.display_name }}</option>
        </select>
        <strong v-else class="df-display text-[13.5px] font-bold text-[var(--text-primary)] truncate max-w-[180px]">
          {{ scene?.display_name || t('tacticalBoard') }}
        </strong>
        <span v-if="gridSummary" class="hidden sm:inline-block px-2 py-0.5 rounded-full bg-[var(--bg-canvas)]/70 border border-[var(--border-subtle)] text-[10.5px] font-mono text-[var(--text-muted)] shrink-0">
          {{ gridSummary }}
        </span>
      </div>

      <div class="flex flex-nowrap overflow-x-auto df-no-scrollbar md:flex-wrap items-center gap-1 min-w-0 max-w-full">
        <button v-if="isGm && managedByParent" type="button" :disabled="!canUndo" class="shrink-0 h-7 w-7 rounded-md grid place-items-center border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] disabled:opacity-40 cursor-pointer" :title="t('tacticalUndo')" @click="emit('undo')"><Undo2 class="h-3.5 w-3.5" /></button>
        <button v-if="isGm && managedByParent" type="button" :disabled="!canRedo" class="shrink-0 h-7 w-7 rounded-md grid place-items-center border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] disabled:opacity-40 cursor-pointer" :title="t('tacticalRedo')" @click="emit('redo')"><Redo2 class="h-3.5 w-3.5" /></button>
        <button v-if="isGm && gameKey" type="button" class="shrink-0 h-7 w-7 rounded-md grid place-items-center border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" :title="t('tacticalCreateSceneTitle')" @click="createSceneOpen = true"><FolderPlus class="h-3.5 w-3.5" /></button>
        <button v-if="isGm && gameKey" type="button" :disabled="convertingMap" class="shrink-0 h-7 w-7 rounded-md grid place-items-center border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" :title="t('tacticalConvertFromMap')" @click="handleConvertMap"><MapIcon class="h-3.5 w-3.5" /></button>
        <TacticalBackdropButton v-if="isGm && scene && gameKey" class="shrink-0" :scene="scene" :game-key="gameKey" :preview-url="resolvedBgUrl" :default-url="defaultBattlemapUrl" :disabled="Boolean(creating)" @applied="emit('update-scene', $event)" />
        <TacticalAiBackdropButton v-if="isGm && scene" class="shrink-0" :scene-title="sceneName || scene.display_name" :rule-id="ruleId" @applied="emit('update-scene', $event)" />
        <TacticalSceneProposalButton v-if="isGm && gameKey" class="shrink-0" :game-key="gameKey" :disabled="creating" @applied="onSceneCreated" />
        <TacticalProceduralMapButton :rule-id="ruleId" v-if="isGm && gameKey" class="shrink-0" :game-key="gameKey" :disabled="creating" @created="onSceneCreated" />
        <button v-if="isGm && scene" type="button" class="shrink-0 h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" :title="t('addToken')" @click="addTokenOpen = true"><UserPlus class="h-3.5 w-3.5" /><span class="hidden xl:inline">{{ t('addToken') }}</span></button>
        <button v-if="isGm" type="button" class="shrink-0 h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" :title="t(showEncounterCr ? 'addEncounter' : 'addEnemyTokens')" @click="encounterOpen = true"><Swords class="h-3.5 w-3.5" /><span class="hidden xl:inline">{{ t(showEncounterCr ? 'addEncounter' : 'addEnemyTokens') }}</span></button>
        <button v-if="isGm" type="button" class="shrink-0 h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" :title="t('importScene')" @click="importModalOpen = true"><Upload class="h-3.5 w-3.5" /><span class="hidden 2xl:inline">{{ t('importScene') }}</span></button>
        <button v-if="isGm && scene" type="button" class="shrink-0 h-7 w-7 rounded-md grid place-items-center border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" :title="t('delete')" @click="emit('delete-scene', scene.canonical_id)"><Trash2 class="h-3.5 w-3.5" /></button>
        <button v-if="isGm && selectedId" type="button" class="shrink-0 h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] cursor-pointer" :title="t('tacticalInspector')" @click="inspectorOpen = !inspectorOpen"><SlidersHorizontal class="h-3.5 w-3.5" /></button>
        <button v-if="isGm && scene" type="button" class="shrink-0 h-7 px-2 rounded-md text-[11.5px] inline-flex items-center gap-1 border cursor-pointer" :class="editMode ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'" :title="t('tacticalEditMode')" @click="editMode = !editMode; editTool = 'select'"><Pencil class="h-3.5 w-3.5" /></button>

        <div class="shrink-0 w-px h-4 bg-[var(--border-subtle)] mx-0.5" />
        <button type="button" class="shrink-0 h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="showGrid ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" :aria-label="t('tacticalToggleGrid')" :aria-pressed="showGrid" @click="showGrid = !showGrid"><Grid3x3 class="h-3.5 w-3.5" /></button>
        <button type="button" class="shrink-0 h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="showLights ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" :aria-label="t('tacticalToggleLights')" :aria-pressed="showLights" @click="showLights = !showLights"><Flame class="h-3.5 w-3.5" /></button>
        <button type="button" class="shrink-0 h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="showWalls ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" :aria-label="t('tacticalToggleWalls')" :aria-pressed="showWalls" @click="showWalls = !showWalls"><Layers class="h-3.5 w-3.5" /></button>
        <button type="button" class="shrink-0 h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="showLabels ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" :aria-label="t('tacticalToggleLabels')" :aria-pressed="showLabels" @click="showLabels = !showLabels"><Eye class="h-3.5 w-3.5" /></button>
        <button type="button" class="shrink-0 h-7 w-7 rounded-md grid place-items-center border cursor-pointer" :class="rulerActive ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-transparent text-[var(--text-muted)]'" :aria-label="t('tacticalToggleRuler')" :aria-pressed="rulerActive" @click="rulerActive = !rulerActive"><Ruler class="h-3.5 w-3.5" /></button>
        <button type="button" class="shrink-0 whitespace-nowrap h-7 px-2.5 rounded-md text-[11.5px] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer ml-1" @click="emit('close')">{{ t('backToStory') }}</button>
      </div>
    </header>

    <TacticalTurnTracker v-if="showManualTurn && scene" :scene="scene" :is-gm="isGm" @set-turn="emit('set-turn', $event)" />

    <!-- Empty No-Scene Prompt -->
    <div v-if="!scene" class="flex-1 grid place-items-center p-8 text-center">
      <div class="space-y-3.5 max-w-md">
        <p class="df-display text-base font-bold text-[var(--text-primary)]">{{ t('noTacticalSceneYet') }}</p>
        <div v-if="isGm" class="flex flex-wrap items-center justify-center gap-2">
          <button type="button" :disabled="creating" class="inline-flex items-center gap-1.5 h-9 px-4 rounded-xl bg-[var(--accent)] text-[var(--accent-fg)] text-xs font-semibold cursor-pointer hover:brightness-110 disabled:opacity-50" @click="emit('quick-battle')"><Zap class="h-3.5 w-3.5" /><span>{{ t(showEncounterCr ? 'quickBattleScene' : 'quickBoardScene') }}</span></button>
          <button v-if="gameKey" type="button" class="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)] cursor-pointer" @click="createSceneOpen = true"><FolderPlus class="h-3.5 w-3.5 text-[var(--accent-strong)]" /><span>{{ t('tacticalCreateSceneTitle') }}</span></button>
          <button v-if="gameKey" type="button" :disabled="convertingMap" class="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)] cursor-pointer" @click="handleConvertMap"><MapIcon class="h-3.5 w-3.5 text-[var(--accent-strong)]" /><span>{{ t('tacticalConvertFromMap') }}</span></button>
          <button type="button" class="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)] cursor-pointer" @click="importModalOpen = true"><Upload class="h-3.5 w-3.5 text-[var(--accent-strong)]" /><span>{{ t('importScene') }}</span></button>
        </div>
      </div>
    </div>

    <!-- Interactive VTT Canvas -->
    <TacticalBoardCanvas
      v-else
      v-model:edit-tool="editTool"
      :scene="scene"
      :resolved-bg-url="resolvedBgUrl"
      :default-battlemap-url="defaultBattlemapUrl"
      :token-portraits="tokenPortraits"
      :show-grid="showGrid"
      :show-lights="showLights"
      :show-walls="showWalls"
      :show-labels="showLabels"
      :ruler-active="rulerActive"
      :edit-mode="isGm && editMode"
      :selected-kind="selectedKind"
      :selected-id="selectedId"
      :is-gm="isGm"
      :active-user-id="activeUserId"
      @select-placeable="selectPlaceable"
      @add-wall="emit('add-wall', $event)"
      @add-light="emit('add-light', $event)"
      @move-token="(id, x, y) => emit('move-token', id, x, y)"
      @update-scene="emit('update-scene', $event)"
      @door-toggle="(id, state) => handleDoorToggle(id, state)"
      @scene-reset="clearSelection"
    >
      <!-- Unified Placeable Inspector (Tokens, Walls/Doors, Lights) -->
      <TacticalPlaceableInspector
        v-if="isGm && inspectorOpen && selectedKind && selectedItemRaw"
        :kind="selectedKind"
        :item="selectedItemRaw"
        :game-key="gameKey"
        :readonly="!isGm"
        @close="inspectorOpen = false"
        @update-token="(tid, p) => { if (isGm) { emit('update-token', tid, p); inspectorOpen = false } }"
        @delete-token="(tid) => { if (isGm) { emit('delete-token', tid); clearSelection() } }"
        @bind-token="openBindDialog"
        @update-wall="(wid, p) => { void handleWallUpdate(wid, p); inspectorOpen = false }"
        @delete-wall="handleWallDelete"
        @update-light="(lid, p) => { void handleLightUpdate(lid, p); inspectorOpen = false }"
        @delete-light="handleLightDelete"
      />
    </TacticalBoardCanvas>

    <!-- Add Token Modal -->
    <DfModal :open="addTokenOpen" :title="t('addToken')" width="max-w-sm" @close="addTokenOpen = false">
      <div class="space-y-3">
        <div class="space-y-1"><label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('characterName') }}</label><DfInput v-model="newTokenName" :placeholder="t('tokenNamePlaceholder')" /></div>
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('tokenDisposition') }}</label>
          <div class="grid grid-cols-3 gap-1.5">
            <button v-for="d in (['friendly', 'neutral', 'hostile'] as const)" :key="d" type="button" class="h-8 rounded-lg border text-xs font-medium cursor-pointer" :class="newTokenDisp === d ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'" @click="newTokenDisp = d">{{ t(d) }}</button>
          </div>
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="addTokenOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :disabled="!newTokenName.trim()" @click="submitAddToken">{{ t('confirm') }}</DfButton>
      </template>
    </DfModal>

    <!-- Quick Temporary Encounter Modal -->
    <DfModal :open="encounterOpen" :title="t(showEncounterCr ? 'addEncounter' : 'addEnemyTokens')" width="max-w-sm" @close="encounterOpen = false">
      <div class="space-y-3">
        <div class="space-y-1"><label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('characterName') }}</label><DfInput v-model="encName" :placeholder="t('tokenNamePlaceholder')" /></div>
        <div class="grid gap-3" :class="showEncounterCr ? 'grid-cols-2' : 'grid-cols-1'">
          <div class="space-y-1"><label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('tacticalCount') }}</label><input v-model.number="encCount" type="number" min="1" max="12" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-[16px] sm:text-xs text-[var(--text-primary)] outline-none" /></div>
          <div v-if="showEncounterCr" class="space-y-1"><label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('challengeRating') }}</label><DfInput v-model="encCr" placeholder="1/2" /></div>
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="encounterOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :disabled="!encName.trim()" @click="submitEncounter">{{ t('confirm') }}</DfButton>
      </template>
    </DfModal>

    <!-- Modals: Import Wizard, Create Scene, Grouped Token Binding -->
    <TacticalImportModal :open="importModalOpen" :game-key="gameKey" @close="importModalOpen = false" @imported="onSceneImported" />
    <CreateSceneDialog :open="createSceneOpen" :game-key="gameKey" @close="createSceneOpen = false" @created="onSceneCreated" />
    <TokenBindDialog v-if="scene" :open="bindDialogOpen" :game-key="gameKey" :scene-id="scene.canonical_id" :token="bindTargetToken" :revision="revision" @close="bindDialogOpen = false" @bound="onTokenBound" />
  </section>
</template>
