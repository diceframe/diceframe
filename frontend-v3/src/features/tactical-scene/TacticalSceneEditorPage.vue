<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft,
  DoorOpen,
  FileJson,
  Flame,
  Layers,
  MapPin,
  Plus,
  Redo2,
  RefreshCw,
  Trash2,
  Undo2,
  Upload,
} from 'lucide-vue-next'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import TacticalBoardPanel from '@/pages/play/TacticalBoardPanel.vue'
import { catalogApi, gamesApi } from '@/api/endpoints'
import { errorMessage, getCurrentGameKey } from '@/api/client'
import type { GameSummary, TacticalSceneProjection } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()

const games = ref<GameSummary[]>([])
const gameKey = ref(String(route.query.game || getCurrentGameKey() || ''))
const scenes = ref<TacticalSceneProjection[]>([])
const activeScene = ref<TacticalSceneProjection | null>(null)
const revision = ref<number | undefined>(undefined)
const loading = ref(false)
const busy = ref(false)

// Undo / Redo snapshot stack for scene properties
const undoStack = ref<Array<Record<string, unknown>>>([])
const redoStack = ref<Array<Record<string, unknown>>>([])

// Placeables inspector / quick editors
const newDoorKind = ref(1)
const newNoteText = ref('')
const actorBindTokenId = ref('')
const actorBindRef = ref('')

// Portable JSON & Foundry Scene Import Wizards
const importModalOpen = ref(false)
const importMode = ref<'portable' | 'foundry'>('portable')
const importJsonText = ref('')
const importPreview = ref<Record<string, unknown> | null>(null)

const LAYERS = ['background', 'grid', 'tiles', 'drawings', 'walls', 'doors', 'lights', 'tokens', 'notes'] as const

const gameOptions = computed(() =>
  games.value.map(g => ({ value: g.game_key, label: `${g.world_name || g.game_key} (R${g.round_number || 1})` })),
)

const rawScene = computed(() => (activeScene.value || {}) as unknown as Record<string, unknown>)

const currentGridType = computed(() => {
  const g = rawScene.value.grid as Record<string, unknown> | undefined
  return String(g?.type || 'square')
})

const tokenOptions = computed(() => {
  const list = Array.isArray(rawScene.value.tokens) ? (rawScene.value.tokens as Array<Record<string, unknown>>) : []
  return list.map(tk => ({ value: String(tk.id || ''), label: String(tk.name || tk.id || '') }))
})

function layerCount(layer: string): number {
  const val = rawScene.value[layer]
  if (Array.isArray(val)) return val.length
  if (layer === 'doors' && Array.isArray(rawScene.value.walls)) {
    return (rawScene.value.walls as Array<Record<string, unknown>>).filter(w => Number(w.door || 0) > 0).length
  }
  return val ? 1 : 0
}

async function loadGamesAndScenes() {
  loading.value = true
  try {
    const res = await gamesApi.list()
    games.value = res.games || []
    if (!gameKey.value && games.value.length) gameKey.value = games.value[0].game_key
    if (gameKey.value) await loadScenes()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

async function loadScenes(targetId?: string) {
  if (!gameKey.value) return
  try {
    const res = await catalogApi.tacticalScenes(gameKey.value)
    scenes.value = res.scenes || []
    const id = targetId || res.active_scene_ref || scenes.value[0]?.canonical_id
    if (id) {
      const detail = await catalogApi.tacticalSceneDetail(gameKey.value, id)
      activeScene.value = detail.scene || null
      revision.value = detail.revision ?? res.revision
    } else {
      activeScene.value = null
      revision.value = res.revision
    }
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function applyScenePatch(patch: Record<string, unknown>, recordUndo = true) {
  if (!gameKey.value || !activeScene.value || busy.value) return
  if (recordUndo) {
    undoStack.value.push({
      grid: rawScene.value.grid,
      darkness: rawScene.value.darkness,
      name: rawScene.value.name,
    })
    redoStack.value = []
  }
  busy.value = true
  try {
    const res = await catalogApi.updateTacticalScene(gameKey.value, activeScene.value.canonical_id, patch, revision.value)
    if (res.revision !== undefined) revision.value = res.revision
    await loadScenes(activeScene.value.canonical_id)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function handleUndo() {
  const prev = undoStack.value.pop()
  if (!prev || !activeScene.value) return
  redoStack.value.push({ grid: rawScene.value.grid, darkness: rawScene.value.darkness, name: rawScene.value.name })
  await applyScenePatch(prev, false)
}

async function handleRedo() {
  const next = redoStack.value.pop()
  if (!next || !activeScene.value) return
  undoStack.value.push({ grid: rawScene.value.grid, darkness: rawScene.value.darkness, name: rawScene.value.name })
  await applyScenePatch(next, false)
}

async function changeGridType(nextType: string) {
  const g = (rawScene.value.grid && typeof rawScene.value.grid === 'object' ? rawScene.value.grid : {}) as Record<string, unknown>
  await applyScenePatch({ grid: { ...g, type: nextType } })
}

async function addDoorPlaceable() {
  if (!gameKey.value || !activeScene.value) return
  busy.value = true
  try {
    await catalogApi.addTacticalWall(
      gameKey.value,
      activeScene.value.canonical_id,
      { endpoints: { x0: 240, y0: 240, x1: 360, y1: 240 }, door: newDoorKind.value, ds: 0 },
      revision.value,
    )
    toast.success(t('tacticalAddDoor'))
    await loadScenes(activeScene.value.canonical_id)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function addNotePlaceable() {
  if (!gameKey.value || !activeScene.value || !newNoteText.value.trim()) return
  busy.value = true
  try {
    await catalogApi.addTacticalPlaceable(
      gameKey.value,
      activeScene.value.canonical_id,
      'notes',
      { text: newNoteText.value.trim(), position: { x: 320, y: 260 } },
      revision.value,
    )
    newNoteText.value = ''
    toast.success(t('tacticalAddNote'))
    await loadScenes(activeScene.value.canonical_id)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function bindActorToToken() {
  if (!gameKey.value || !activeScene.value || !actorBindTokenId.value) return
  busy.value = true
  try {
    await catalogApi.updateTacticalToken(
      gameKey.value,
      activeScene.value.canonical_id,
      actorBindTokenId.value,
      { actor_ref: actorBindRef.value.trim() || null },
      revision.value,
    )
    toast.success(t('saved'))
    await loadScenes(activeScene.value.canonical_id)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

function openImport(mode: 'portable' | 'foundry') {
  importMode.value = mode
  importJsonText.value = ''
  importPreview.value = null
  importModalOpen.value = true
}

async function onImportFilePick(ev: Event) {
  const file = (ev.target as HTMLInputElement).files?.[0]
  if (!file) return
  importJsonText.value = await file.text()
}

async function runImportPreview() {
  if (!gameKey.value || !importJsonText.value.trim()) return
  busy.value = true
  try {
    const parsed = JSON.parse(importJsonText.value)
    importPreview.value = importMode.value === 'foundry'
      ? await catalogApi.foundryScenePreview(gameKey.value, parsed)
      : await catalogApi.previewImportTacticalScene(gameKey.value, parsed)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function runImportCommit() {
  if (!gameKey.value || !importJsonText.value.trim()) return
  busy.value = true
  try {
    const parsed = JSON.parse(importJsonText.value)
    if (importMode.value === 'foundry') {
      await catalogApi.foundrySceneCommit(gameKey.value, {
        plan: importPreview.value?.plan ?? parsed,
        plan_digest: importPreview.value?.plan_digest,
        operation_id: `fvtt-${Date.now()}`,
      })
    } else {
      await catalogApi.importTacticalScene(gameKey.value, parsed)
    }
    toast.success(t('importSuccess'))
    importModalOpen.value = false
    await loadScenes()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

onMounted(() => void loadGamesAndScenes())
</script>

<template>
  <DfPageShell
    :title="t('tacticalEditorTitle')"
    :subtitle="t('tacticalEditorSubtitle')"
    eyebrow="TACTICAL STUDIO"
  >
    <template #actions>
      <div class="flex flex-wrap items-center gap-2">
        <div class="w-56">
          <DfSelect v-model="gameKey" :options="gameOptions" @update:model-value="() => loadScenes()" />
        </div>
        <DfButton size="sm" variant="outline" :disabled="!undoStack.length || busy" @click="handleUndo">
          <Undo2 class="h-3.5 w-3.5" />
          <span>{{ t('tacticalUndo') }}</span>
        </DfButton>
        <DfButton size="sm" variant="outline" :disabled="!redoStack.length || busy" @click="handleRedo">
          <Redo2 class="h-3.5 w-3.5" />
          <span>{{ t('tacticalRedo') }}</span>
        </DfButton>
        <DfButton size="sm" variant="outline" @click="openImport('portable')">
          <FileJson class="h-3.5 w-3.5" />
          <span>{{ t('tacticalImportJson') }}</span>
        </DfButton>
        <DfButton size="sm" variant="primary" @click="openImport('foundry')">
          <Upload class="h-3.5 w-3.5" />
          <span>{{ t('tacticalImportFvtt') }}</span>
        </DfButton>
        <DfButton v-if="gameKey" size="sm" variant="ghost" @click="router.push({ name: 'play', query: { game: gameKey } })">
          <ArrowLeft class="h-3.5 w-3.5" />
          <span>{{ t('navPlay') }}</span>
        </DfButton>
      </div>
    </template>

    <div class="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_320px] gap-4 min-h-[70vh]">
      <!-- Main Interactive Tactical Board Canvas -->
      <div class="min-h-[620px] rounded-2xl overflow-hidden border border-[var(--border-subtle)]">
        <TacticalBoardPanel
          :scene="activeScene"
          :scenes="scenes"
          :game-key="gameKey"
          :creating="busy"
          @quick-battle="async () => { await catalogApi.quickBattleScene(gameKey); await loadScenes() }"
          @select-scene="async (id) => { await catalogApi.activateTacticalScene(gameKey, id, revision); await loadScenes(id) }"
          @import-scene="async (file) => { const def = JSON.parse(await file.text()); await catalogApi.importTacticalScene(gameKey, def); await loadScenes() }"
          @delete-scene="async (id) => { await catalogApi.deleteTacticalScene(gameKey, id, revision); await loadScenes() }"
          @move-token="async (tid, x, y) => { if (!activeScene) return; await catalogApi.updateTacticalToken(gameKey, activeScene.canonical_id, tid, { position: { x, y } }, revision); await loadScenes(activeScene.canonical_id) }"
          @update-token="async (tid, p) => { if (!activeScene) return; await catalogApi.updateTacticalToken(gameKey, activeScene.canonical_id, tid, p, revision); await loadScenes(activeScene.canonical_id) }"
          @add-token="async (p) => { if (!activeScene) return; await catalogApi.addTacticalToken(gameKey, activeScene.canonical_id, p, revision); await loadScenes(activeScene.canonical_id) }"
          @delete-token="async (tid) => { if (!activeScene) return; await catalogApi.deleteTacticalToken(gameKey, activeScene.canonical_id, tid, revision); await loadScenes(activeScene.canonical_id) }"
          @add-wall="async (p) => { if (!activeScene) return; await catalogApi.addTacticalWall(gameKey, activeScene.canonical_id, p, revision); await loadScenes(activeScene.canonical_id) }"
          @add-light="async (p) => { if (!activeScene) return; await catalogApi.addTacticalLight(gameKey, activeScene.canonical_id, p, revision); await loadScenes(activeScene.canonical_id) }"
          @update-scene="applyScenePatch"
          @add-encounter="async (p) => { if (!activeScene) return; for (let i = 0; i < p.count; i++) await catalogApi.addTacticalToken(gameKey, activeScene.canonical_id, { name: `${p.name} #${i + 1}`, disposition: 'hostile' }, revision); await loadScenes(activeScene.canonical_id) }"
          @close="router.push({ name: 'play', query: { game: gameKey } })"
        />
      </div>

      <!-- Right Studio Inspector: Grid, Doors, Notes, Token Actor Binding, 9-Layer Outline -->
      <aside class="space-y-4">
        <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
          <div class="flex items-center justify-between">
            <h2 class="text-xs font-semibold uppercase tracking-wider text-[var(--accent-strong)]">{{ t('tacticalGridType') }}</h2>
            <DfButton size="xs" variant="ghost" :loading="loading" @click="loadScenes(activeScene?.canonical_id)">
              <RefreshCw class="h-3.5 w-3.5" />
            </DfButton>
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
                :options="[{ value: '1', label: 'Door (Normal)' }, { value: '2', label: 'Door (Secret)' }]"
                @update:model-value="(v) => { newDoorKind = Number(v) }"
              />
            </div>
            <DfButton size="xs" variant="outline" :disabled="!activeScene" :loading="busy" @click="addDoorPlaceable">
              <Plus class="h-3.5 w-3.5" />
            </DfButton>
          </div>
          <div class="flex gap-2">
            <input
              v-model="newNoteText"
              type="text"
              :placeholder="t('tacticalAddNote')"
              class="flex-1 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-xs"
            >
            <DfButton size="xs" variant="outline" :disabled="!activeScene" :loading="busy" @click="addNotePlaceable">
              <MapPin class="h-3.5 w-3.5" />
            </DfButton>
          </div>
        </section>

        <!-- Token Actor Binding -->
        <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-2.5">
          <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
            <Flame class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('tacticalActorBind') }}</span>
          </div>
          <DfSelect v-model="actorBindTokenId" :options="tokenOptions" />
          <div class="flex gap-2">
            <input
              v-model="actorBindRef"
              type="text"
              :placeholder="t('tacticalActorRefPlaceholder')"
              class="flex-1 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-xs font-mono"
            >
            <DfButton size="xs" variant="primary" :disabled="!actorBindTokenId" :loading="busy" @click="bindActorToToken">
              {{ t('save') }}
            </DfButton>
          </div>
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

    <!-- Portable JSON & Foundry Scene Import Modal -->
    <DfModal
      :open="importModalOpen"
      :title="importMode === 'foundry' ? t('tacticalImportFvtt') : t('tacticalImportJson')"
      size="lg"
      @update:open="importModalOpen = $event"
    >
      <div class="space-y-3">
        <div class="flex items-center justify-between gap-2">
          <input type="file" accept=".json" class="text-xs text-[var(--text-secondary)]" @change="onImportFilePick">
          <div class="flex gap-2">
            <DfButton size="xs" variant="outline" :loading="busy" @click="runImportPreview">{{ t('tacticalPreviewImport') }}</DfButton>
            <DfButton size="xs" variant="primary" :loading="busy" @click="runImportCommit">{{ t('tacticalCommitImport') }}</DfButton>
          </div>
        </div>
        <textarea
          v-model="importJsonText"
          rows="7"
          placeholder="{ ... }"
          class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-xs font-mono"
        />
        <pre v-if="importPreview" class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)] p-3 text-[11px] font-mono text-[var(--text-secondary)] overflow-auto max-h-52">{{ JSON.stringify(importPreview, null, 2) }}</pre>
      </div>
    </DfModal>
  </DfPageShell>
</template>
