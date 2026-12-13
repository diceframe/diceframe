<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import type { MapData, SceneGalleryItem } from '@/api/types'
import { errorMessage } from '@/api/client'
import { fetchTacticalScenes, type TacticalSceneProjection } from '@/api/tacticalScene'
import { fetchGeneratedImages, useGeneratedImageAsMapBackground } from '@/api/generatedImages'
import { useLocale } from '@/composables/useLocale'
import { useToast } from '@/composables/useToast'
import Modal from '@/components/ui/Modal.vue'
import MapGraph from '@/components/play/MapGraph.vue'
import SceneImageBlock from '@/components/play/SceneImageBlock.vue'
import TravelPanel from '@/components/play/TravelPanel.vue'
import { scenePanelCopy } from './copy'

const props = defineProps<{
  gameKey: string
  map?: MapData | null
  currentScene?: string
  isGm?: boolean
  docked?: boolean
}>()
const emit = defineEmits<{
  close: []
  'open-map': []
  'open-background': []
  'open-board': [sceneId: string]
  'background-saved': []
  'lore-click': [name: string]
}>()

const { locale, t } = useLocale()
const toast = useToast()
const router = useRouter()
const copy = computed(() => scenePanelCopy(locale.value))
// The scene panel is where a party decides where it goes next, so the journey
// belongs here rather than behind the map.  Departure is about where you stand
// right now, and this panel is the one that already answers that.
const mapLocations = computed(() => props.map?.locations || [])
const mapCurrentLocationId = computed(() => props.map?.current_location_id || '')

const tabs = ['locations', 'tactical', 'gallery'] as const
type Tab = typeof tabs[number]
const selected = ref<Tab>('locations')

const scenes = ref<TacticalSceneProjection[]>([])
const activeSceneRef = ref<string | null>(null)
const scenesLoading = ref(false)
const scenesError = ref('')
const scenesLoaded = ref(false)

const galleryItems = ref<SceneGalleryItem[]>([])
const galleryLoading = ref(false)
const galleryError = ref('')
const galleryLoaded = ref(false)
const applyingId = ref('')

const tacticalTo = computed(() => ({
  path: '/tactical-scene',
  query: props.gameKey ? { game: props.gameKey } : undefined,
}))
const tacticalHref = computed(() => router.resolve(tacticalTo.value).href)
function openTactical(event: MouseEvent): void {
  event.preventDefault()
  void router.push(tacticalTo.value)
}

watch(() => props.gameKey, () => {
  selected.value = 'locations'
  scenes.value = []
  activeSceneRef.value = null
  scenesError.value = ''
  scenesLoaded.value = false
  galleryItems.value = []
  galleryError.value = ''
  galleryLoaded.value = false
})

watch(selected, async (tab) => {
  if (tab === 'tactical' && !scenesLoaded.value && !scenesLoading.value) {
    scenesLoading.value = true
    scenesError.value = ''
    try {
      const response = await fetchTacticalScenes(props.gameKey)
      scenes.value = response.scenes || []
      activeSceneRef.value = response.active_scene_ref || null
      scenesLoaded.value = true
    } catch (cause: unknown) {
      scenesError.value = errorMessage(cause)
    } finally {
      scenesLoading.value = false
    }
  }
  if (tab === 'gallery' && !galleryLoaded.value && !galleryLoading.value) {
    galleryLoading.value = true
    galleryError.value = ''
    try {
      galleryItems.value = await fetchGeneratedImages(props.gameKey, 'scene')
      galleryLoaded.value = true
    } catch (cause: unknown) {
      galleryError.value = errorMessage(cause)
    } finally {
      galleryLoading.value = false
    }
  }
}, { immediate: true })

function gridLabel(scene: TacticalSceneProjection): string {
  const grid = scene.grid
  if (!grid || grid.type === 'gridless' || !grid.size) return copy.value.gridless
  return `${grid.type} · ${grid.size}px`
}

async function applyAsBackground(item: SceneGalleryItem) {
  if (!props.gameKey || applyingId.value) return
  applyingId.value = item.asset_id
  try {
    await useGeneratedImageAsMapBackground(props.gameKey, item.asset_id)
    toast.success(t('mapBackgroundSet'))
    emit('background-saved')
  } catch (cause: unknown) {
    toast.error(errorMessage(cause))
  } finally {
    applyingId.value = ''
  }
}
</script>

<template>
  <component
    :is="docked ? 'div' : Modal"
    v-bind="docked ? { class: 'scene-panel-dock-wrap' } : { title: copy.title, dialogClass: 'scene-panel-dialog' }"
    @close="emit('close')"
  >
    <header v-if="docked" class="scene-panel-dock-head">
      <strong>{{ copy.title }}</strong>
      <span v-if="currentScene" class="scene-panel-dock-current">{{ currentScene }}</span>
    </header>
    <div class="scene-panel" :class="{ 'is-docked': docked }" data-testid="scene-panel">
      <div class="scene-panel-tabs" role="tablist" :aria-label="copy.title">
        <button v-for="tab in tabs" :key="tab" type="button" role="tab"
          :aria-selected="selected === tab" :class="{ active: selected === tab }"
          :data-testid="`scene-tab-${tab}`" @click="selected = tab">
          {{ copy[tab] }}
        </button>
      </div>

      <section v-show="selected === 'locations'" class="scene-panel-pane" role="tabpanel">
        <MapGraph :map="map" :current-scene="currentScene" variant="preview" :show-header="false" @lore-click="emit('lore-click', $event)" />
        <div class="scene-panel-actions">
          <button type="button" data-testid="scene-panel-open-large" @click="emit('open-map')">{{ copy.openLarge }}</button>
          <button v-if="isGm" type="button" data-testid="scene-panel-background" @click="emit('open-background')">{{ copy.background }}</button>
        </div>
        <TravelPanel
          v-if="gameKey && mapLocations.length"
          :game-key="gameKey"
          :is-gm="isGm"
          :locations="mapLocations"
          :current-location-id="mapCurrentLocationId"
          hide-when-unavailable
        />
      </section>

      <section v-show="selected === 'tactical'" class="scene-panel-pane" role="tabpanel">
        <p v-if="scenesLoading" class="scene-panel-hint">{{ copy.loading }}</p>
        <p v-else-if="scenesError" class="scene-panel-hint scene-panel-error" role="alert">{{ scenesError }}</p>
        <template v-else>
          <p v-if="!scenes.length" class="scene-panel-hint">{{ copy.empty }}</p>
          <ul v-else class="scene-panel-list">
            <li v-for="scene in scenes" :key="scene.canonical_id" class="scene-panel-row">
              <span class="scene-panel-row-copy">
                <strong>{{ scene.display_name || scene.canonical_id }}</strong>
                <small>{{ gridLabel(scene) }}<template v-if="activeSceneRef === scene.canonical_id"> · {{ copy.active }}</template></small>
              </span>
              <button class="scene-panel-open" type="button" data-testid="scene-panel-open-board" @click="emit('open-board', scene.canonical_id)">{{ copy.openInStage }}</button>
            </li>
          </ul>
          <a class="scene-panel-manage" :href="tacticalHref" @click="openTactical">{{ copy.manage }}</a>
        </template>
      </section>

      <section v-show="selected === 'gallery'" class="scene-panel-pane" role="tabpanel">
        <p v-if="galleryLoading" class="scene-panel-hint">{{ copy.loading }}</p>
        <p v-else-if="galleryError" class="scene-panel-hint scene-panel-error" role="alert">{{ galleryError }}</p>
        <p v-else-if="!galleryItems.length" class="scene-panel-hint">{{ t('sceneGalleryEmpty') }}</p>
        <div v-else class="scene-panel-gallery" data-testid="scene-gallery">
          <div v-for="item in galleryItems" :key="item.generation_id" class="scene-panel-gallery-item">
            <SceneImageBlock :asset-id="item.asset_id" :game-key="gameKey" :alt="item.prompt || ''" />
            <p v-if="item.prompt" class="scene-panel-gallery-prompt">{{ item.prompt }}</p>
            <button v-if="isGm" type="button" class="ghost" :disabled="applyingId === item.asset_id" @click="applyAsBackground(item)">
              {{ applyingId === item.asset_id ? '…' : copy.background }}
            </button>
          </div>
        </div>
      </section>
    </div>
  </component>
</template>

<style scoped>
.scene-panel-dock-wrap { display: flex; flex-direction: column; gap: 10px; padding: 14px 12px; min-height: 100%; box-sizing: border-box; }
.scene-panel-dock-head { display: flex; flex-direction: column; gap: 3px; padding-bottom: 8px; border-bottom: 1px solid var(--df-border-soft); }
.scene-panel-dock-head strong { font-family: var(--df-font-title); font-size: 15px; color: var(--df-accent-strong); letter-spacing: 0.03em; }
.scene-panel-dock-current { font-size: 12px; color: var(--df-text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.scene-panel { display: grid; gap: 12px; min-width: 0; }
.scene-panel-tabs { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 4px; padding: 4px; border-radius: 10px; background: var(--df-control-bg); border: 1px solid var(--df-border-soft); }
.scene-panel-tabs button { min-height: 36px; padding: 5px 4px; border: 0; border-radius: 7px; background: transparent; color: var(--df-text-secondary); font-size: 12.5px; cursor: pointer; }
.scene-panel-tabs button.active { background: color-mix(in srgb, var(--df-accent) 18%, var(--df-surface-1)); color: var(--df-accent-strong); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--df-accent) 44%, transparent); }
.scene-panel-tabs button:not(.active):hover { background: var(--df-hover); color: var(--df-text); }
.scene-panel-pane { display: grid; gap: 10px; min-width: 0; }
.scene-panel-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.scene-panel-hint { margin: 0; color: var(--df-text-muted); font-size: 13px; }
.scene-panel-error { color: var(--df-danger-strong); }
.scene-panel-list { display: grid; gap: 8px; margin: 0; padding: 0; list-style: none; }
.scene-panel-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 9px 11px; border: 1px solid var(--df-border-soft); border-radius: var(--df-radius-md); background: color-mix(in srgb, var(--df-surface-2) 80%, transparent); }
.scene-panel-row-copy { display: grid; gap: 2px; min-width: 0; }
.scene-panel-row-copy strong { overflow: hidden; font-size: 13px; text-overflow: ellipsis; white-space: nowrap; }
.scene-panel-row-copy small { color: var(--df-text-muted); font-size: 11px; }
.scene-panel-open { flex: 0 0 auto; display: inline-flex; align-items: center; min-height: 32px; padding: 4px 12px; border-radius: 6px; border: 1px solid var(--df-accent); background: color-mix(in srgb, var(--df-accent) 14%, var(--df-surface-1)); color: var(--df-accent-strong); font-size: 12px; text-decoration: none; cursor: pointer; }
.scene-panel-open:hover { background: var(--df-accent); color: var(--df-on-accent); }
.scene-panel-manage { justify-self: start; color: var(--df-interactive-strong); font-size: 12px; }
.scene-panel-gallery { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 12px; max-height: 58vh; overflow-y: auto; padding: 2px; }
.scene-panel.is-docked .scene-panel-gallery { grid-template-columns: 1fr; max-height: none; overflow-y: visible; }
.scene-panel-gallery-item { display: flex; flex-direction: column; gap: 6px; padding: 8px; border: 1px solid var(--df-border-soft); border-radius: 10px; background: color-mix(in srgb, var(--df-surface-2) 60%, transparent); }
.scene-panel-gallery-prompt { margin: 0; color: var(--df-text-muted); font-size: 12px; line-height: 1.5; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
</style>