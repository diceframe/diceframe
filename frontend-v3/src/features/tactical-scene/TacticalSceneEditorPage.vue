<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft,
  DoorOpen,
  FileJson,
  FolderPlus,
  Layers,
  Link2,
  Map as MapIcon,
  MapPin,
  Plus,
  Redo2,
  Undo2,
  Upload,
  X,
} from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfMoreMenu from '@/components/ui/DfMoreMenu.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'
import TacticalBoardPanel from '@/pages/play/TacticalBoardPanel.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage, getCurrentGameKey } from '@/api/client'
import type { GameSummary } from '@/api/types'
import { usePageRefresh, useTacticalSceneState } from '@/composables'
import { useAppLocale } from '@/lib/i18n'
import { buildGameOptions } from '@/features/play/gameOptions'
import { useToastStore } from '@/stores/useToastStore'
import CreateSceneDialog from './CreateSceneDialog.vue'
import TacticalImportModal from './TacticalImportModal.vue'
import TacticalSceneStyleCard from './TacticalSceneStyleCard.vue'
import TokenBindDialog from './TokenBindDialog.vue'
import { WALL_BLOCKS_RESTRICTION } from './tacticalDocument'

const route = useRoute()
const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()

const games = ref<GameSummary[]>([])
const gameKey = ref(String(route.query.game || getCurrentGameKey() || ''))
const loading = ref(false)

const {
  scenesList: scenes,
  activeScene,
  activeSceneRevision: revision,
  creatingBoard: busy,
  canUndo,
  canRedo,
  undo,
  redo,
  loadTacticalScene,
  createQuickBattle,
  convertMapBackground,
  selectScene,
  importScene,
  deleteScene,
  moveToken,
  updateToken,
  addToken,
  deleteToken,
  addWall,
  updateWall,
  toggleDoor,
  deleteWall,
  addLight,
  updateLight,
  deleteLight,
  addNote,
  updateScene,
  addEncounter,
} = useTacticalSceneState(gameKey)

const newDoorKind = ref(1)
const newNoteText = ref('')
const selectedBindTokenId = ref('')
const bindDialogOpen = ref(false)
const createSceneOpen = ref(false)
const importModalOpen = ref(false)
const importInitialMode = ref<'portable' | 'foundry'>('portable')
const showMobileNotice = ref(true)

const mobileActionItems = computed<DfMoreMenuItem[]>(() => [
  { id: 'undo', label: t('tacticalUndo'), icon: Undo2, disabled: !canUndo.value || busy.value, onSelect: () => undo() },
  { id: 'redo', label: t('tacticalRedo'), icon: Redo2, disabled: !canRedo.value || busy.value, onSelect: () => redo() },
  { id: 'convert', label: t('tacticalConvertFromMap'), icon: MapIcon, disabled: !gameKey.value || busy.value, dividerBefore: true, onSelect: () => convertMapBackground() },
  { id: 'import-json', label: t('tacticalImportJson'), icon: FileJson, onSelect: () => openImport('portable') },
  { id: 'import-fvtt', label: t('tacticalImportFvtt'), icon: Upload, onSelect: () => openImport('foundry') },
])

const LAYERS = ['background', 'grid', 'tiles', 'drawings', 'walls', 'doors', 'lights', 'tokens', 'notes'] as const

const gameOptions = computed(() => buildGameOptions(games.value))
const selectedGame = computed(() => games.value.find(g => g.game_key === gameKey.value) || null)
const activeUserId = computed(() => String(selectedGame.value?.gm_uid || ''))

const rawScene = computed(() => (activeScene.value || {}) as unknown as Record<string, unknown>)

const currentGridType = computed(() => {
  const g = rawScene.value.grid as Record<string, unknown> | undefined
  return String(g?.type || 'square')
})

const placeables = computed(() => (activeScene.value?.placeables || {}) as Record<string, Record<string, Record<string, unknown>> | undefined>)

const tokenOptions = computed(() =>
  Object.entries(placeables.value.tokens || {}).map(([id, tk]) => ({
    value: String(tk.canonical_id || id),
    label: String((tk.display as Record<string, unknown> | undefined)?.name || tk.name || id),
  })),
)

const selectedBindToken = computed(() =>
  selectedBindTokenId.value ? placeables.value.tokens?.[selectedBindTokenId.value] || null : null,
)

function layerCount(layer: string): number {
  if (layer === 'background') return activeScene.value?.background ? 1 : 0
  if (layer === 'grid') return activeScene.value?.grid ? 1 : 0
  if (layer === 'doors') {
    return Object.values(placeables.value.walls || {}).filter(w => Number(w.door || 0) > 0).length
  }
  const bucket = placeables.value[layer]
  return bucket && typeof bucket === 'object' ? Object.keys(bucket).length : 0
}

async function loadGamesAndScenes() {
  loading.value = true
  try {
    const res = await gamesApi.list()
    games.value = res.games || []
    if (!gameKey.value && games.value.length) gameKey.value = games.value[0].game_key
    if (gameKey.value) await loadTacticalScene(undefined, true)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

async function changeGridType(nextType: string) {
  const g = (rawScene.value.grid && typeof rawScene.value.grid === 'object' ? rawScene.value.grid : {}) as Record<string, unknown>
  await updateScene({ grid: { ...g, type: nextType } })
}

async function addDoorPlaceable() {
  if (!activeScene.value) return
  await addWall({
    endpoints: { x0: 240, y0: 240, x1: 360, y1: 240 },
    door: newDoorKind.value,
    door_state: 0,
    restrictions: { move: WALL_BLOCKS_RESTRICTION, sight: WALL_BLOCKS_RESTRICTION, sound: 0, light: 0 },
  })
  toast.success(t('tacticalAddDoor'))
}

async function addNotePlaceable() {
  if (!activeScene.value || !newNoteText.value.trim()) return
  await addNote(newNoteText.value.trim())
  newNoteText.value = ''
  toast.success(t('tacticalAddNote'))
}

function openImport(mode: 'portable' | 'foundry') {
  importInitialMode.value = mode
  importModalOpen.value = true
}

onMounted(() => void loadGamesAndScenes())
usePageRefresh(() => loadTacticalScene(activeScene.value?.canonical_id))
</script>

<template>
  <DfPageShell
    :title="t('tacticalEditorTitle')"
    :subtitle="t('tacticalEditorSubtitle')"
    eyebrow="TACTICAL STUDIO"
  >
    <template #actions>
      <div class="flex flex-wrap items-center gap-2">
        <div class="min-w-0 flex-1 sm:flex-none sm:w-56">
          <DfSelect v-model="gameKey" :options="gameOptions" @update:model-value="() => loadTacticalScene(undefined, true)" />
        </div>
        <div class="hidden md:contents">
          <DfButton size="sm" variant="outline" :disabled="!canUndo || busy" @click="undo">
            <Undo2 class="h-3.5 w-3.5" />
            <span>{{ t('tacticalUndo') }}</span>
          </DfButton>
          <DfButton size="sm" variant="outline" :disabled="!canRedo || busy" @click="redo">
            <Redo2 class="h-3.5 w-3.5" />
            <span>{{ t('tacticalRedo') }}</span>
          </DfButton>
        </div>
        <DfButton size="sm" variant="outline" :disabled="!gameKey" @click="createSceneOpen = true">
          <FolderPlus class="h-3.5 w-3.5" />
          <span>{{ t('tacticalCreateSceneTitle') }}</span>
        </DfButton>
        <div class="hidden md:contents">
          <DfButton size="sm" variant="outline" :disabled="!gameKey || busy" @click="convertMapBackground">
            <MapIcon class="h-3.5 w-3.5" />
            <span>{{ t('tacticalConvertFromMap') }}</span>
          </DfButton>
          <DfButton size="sm" variant="outline" @click="openImport('portable')">
            <FileJson class="h-3.5 w-3.5" />
            <span>{{ t('tacticalImportJson') }}</span>
          </DfButton>
          <DfButton size="sm" variant="primary" @click="openImport('foundry')">
            <Upload class="h-3.5 w-3.5" />
            <span>{{ t('tacticalImportFvtt') }}</span>
          </DfButton>
        </div>
        <div class="md:hidden">
          <DfMoreMenu :items="mobileActionItems" size="sm" :label="t('mobileSceneTools')" :busy="busy" />
        </div>
        <DfButton v-if="gameKey" size="sm" variant="ghost" @click="router.push({ name: 'play', query: { game: gameKey } })">
          <ArrowLeft class="h-3.5 w-3.5" />
          <span>{{ t('navPlay') }}</span>
        </DfButton>
      </div>
    </template>

    <div v-if="showMobileNotice" class="md:hidden mb-3">
      <DfAlert variant="info">
        {{ t('mobileDesktopRecommendedTactical') }}
        <template #action>
          <DfButton size="xs" variant="ghost" :aria-label="t('close')" :title="t('close')" @click="showMobileNotice = false">
            <X class="h-3.5 w-3.5" />
          </DfButton>
        </template>
      </DfAlert>
    </div>

    <div class="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_320px] gap-4 md:min-h-[70vh]">
      <div class="h-[52dvh] min-h-[300px] md:min-h-[620px] md:h-auto rounded-2xl overflow-hidden border border-[var(--border-subtle)]">
        <TacticalBoardPanel
          :scene="activeScene"
          :scenes="scenes"
          :game-key="gameKey"
          :rule-id="selectedGame?.rule_id"
          :revision="revision"
          :creating="busy"
          :can-undo="canUndo"
          :can-redo="canRedo"
          is-gm
          :active-user-id="activeUserId"
          managed-by-parent
          @quick-battle="createQuickBattle"
          @select-scene="selectScene"
          @import-scene="importScene"
          @delete-scene="deleteScene"
          @move-token="moveToken"
          @update-token="updateToken"
          @add-token="addToken"
          @delete-token="deleteToken"
          @add-wall="addWall"
          @update-wall="updateWall"
          @delete-wall="deleteWall"
          @toggle-door="toggleDoor"
          @add-light="addLight"
          @update-light="updateLight"
          @delete-light="deleteLight"
          @update-scene="updateScene"
          @add-encounter="addEncounter"
          @convert-map="convertMapBackground"
          @scene-created="(id) => loadTacticalScene(id, true)"
          @scene-imported="() => loadTacticalScene(undefined, true)"
          @undo="undo"
          @redo="redo"
          @close="router.push({ name: 'play', query: { game: gameKey } })"
        />
      </div>

      <!-- Right Studio Inspector -->
      <aside class="space-y-4">
        <TacticalSceneStyleCard
          :scene="activeScene"
          :busy="busy"
          @apply="updateScene"
        />

        <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
          <div class="flex items-center justify-between">
            <h2 class="text-xs font-semibold uppercase tracking-wider text-[var(--accent-strong)]">{{ t('tacticalGridType') }}</h2>
          </div>
          <DfSelect
            :model-value="currentGridType"
            :options="[
              { value: 'square', label: t('tacticalGridSquare') },
              { value: 'hex_odd_r', label: t('tacticalGridHex') },
              { value: 'gridless', label: t('tacticalGridNone') },
            ]"
            @update:model-value="(v) => changeGridType(String(v))"
          />
        </section>

        <!-- Doors & Map Notes -->
        <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
          <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
            <DoorOpen class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('tacticalAddDoor') }} / {{ t('tacticalAddNote') }}</span>
          </div>
          <div class="flex gap-2">
            <div class="flex-1">
              <DfSelect
                :model-value="String(newDoorKind)"
                :options="[{ value: '1', label: t('tacticalDoorNormal') }, { value: '2', label: t('tacticalDoorSecret') }]"
                @update:model-value="(v) => { newDoorKind = Number(v) }"
              />
            </div>
            <DfButton size="xs" variant="outline" :disabled="!activeScene" :loading="busy" :title="t('tacticalAddDoor')" :aria-label="t('tacticalAddDoor')" @click="addDoorPlaceable">
              <Plus class="h-3.5 w-3.5" />
            </DfButton>
          </div>
          <div class="flex gap-2">
            <input
              v-model="newNoteText"
              type="text"
              :placeholder="t('tacticalAddNote')"
              class="flex-1 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[16px] sm:text-xs"
            >
            <DfButton size="xs" variant="outline" :disabled="!activeScene" :loading="busy" :title="t('tacticalAddNote')" :aria-label="t('tacticalAddNote')" @click="addNotePlaceable">
              <MapPin class="h-3.5 w-3.5" />
            </DfButton>
          </div>
        </section>

        <!-- Grouped Token Actor Binding (Replaces raw ID text box!) -->
        <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-2.5">
          <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
            <Link2 class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('tacticalActorBind') }}</span>
          </div>
          <DfSelect v-model="selectedBindTokenId" :options="tokenOptions" />
          <DfButton
            size="xs"
            variant="primary"
            class="w-full"
            :disabled="!selectedBindToken || !activeScene"
            @click="bindDialogOpen = true"
          >
            <Link2 class="h-3.5 w-3.5" />
            <span>{{ t('tacticalOpenBindPicker') }}</span>
          </DfButton>
        </section>

        <!-- 9-Layer Scene Outline -->
        <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-2">
          <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
            <Layers class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('tacticalLayerOutline') }}</span>
          </div>
          <div class="space-y-1">
            <div
              v-for="layer in LAYERS"
              :key="layer"
              class="flex items-center justify-between px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface-2)]/70 text-xs"
            >
              <span class="capitalize text-[var(--text-secondary)]">{{ layer }}</span>
              <span class="font-mono text-[11px] text-[var(--accent-strong)]">{{ layerCount(layer) }}</span>
            </div>
          </div>
        </section>
      </aside>
    </div>

    <TacticalImportModal
      :open="importModalOpen"
      :game-key="gameKey"
      :initial-mode="importInitialMode"
      @close="importModalOpen = false"
      @imported="loadTacticalScene(undefined, true)"
    />

    <CreateSceneDialog
      :open="createSceneOpen"
      :game-key="gameKey"
      @close="createSceneOpen = false"
      @created="(id) => loadTacticalScene(id, true)"
    />

    <TokenBindDialog
      v-if="activeScene"
      :open="bindDialogOpen"
      :game-key="gameKey"
      :scene-id="activeScene.canonical_id"
      :token="selectedBindToken"
      :revision="revision"
      @close="bindDialogOpen = false"
      @bound="loadTacticalScene(activeScene.canonical_id)"
    />
  </DfPageShell>
</template>
