<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { apiBlob } from '@/api/client'
import { downloadResponse } from '@/lib/browser'
import { renderHd2dPreviewDataUrl } from '../hd2d/hd2dPreview'
import { townSound } from '../sound'
import { useTownStore } from '../store'
import {
  isTownBuildingKind,
  TOWN_BUILDING_KINDS,
  TOWN_WORLD_PROP_KINDS,
  type TownMapTemplate,
  type TownPropKind,
  type TownWorldPropKind,
} from '../types'
import { randomSeedCode } from '../worldSeed'
import TownIcon from './TownIcon.vue'

const store = useTownStore()

type ForgeTab = 'terrain' | 'templates' | 'buildings' | 'props' | 'vault'
const activeTab = ref<ForgeTab>('terrain')

// Tab 1: Live HD-2D Terrain Topology, Seed, Weather & Time-of-Day
const hd2dTopologies = ['river_valley', 'snow_hollow', 'island_ring', 'peninsula', 'twin_rivers', 'ring_town'] as const
const draftTopology = ref('river_valley')
const draftSeed = ref('')
const draftWeather = ref<'sunny' | 'rainy'>('sunny')
const draftMinutes = ref(540)
const applyingWorld = ref(false)

// Tab 2: Reusable Map Layout Templates
const tplName = ref('')
const tplDesc = ref('')
const savingTemplate = ref(false)
const applyingTemplateId = ref('')

// Tab 3: 12 Native 3D Buildings (auto-synced as AI locations!)
const buildingKinds = TOWN_BUILDING_KINDS
const draftBuildingName = ref('')
const editingLabelId = ref('')
const editingLabelText = ref('')

// Tab 4: 20 Native 3D Props with clean category filter
type PropCategory = 'all' | 'lights' | 'civic' | 'camp' | 'craft'
const propCategory = ref<PropCategory>('all')
const PROP_CATEGORIES: Record<Exclude<PropCategory, 'all'>, TownWorldPropKind[]> = {
  lights: ['campfire', 'lantern_post', 'wind_lantern', 'brazier', 'altar'],
  civic: ['bench', 'noticeboard', 'stone_well', 'statue', 'stone_table', 'flower_bed', 'signpost'],
  camp: ['camp_tent', 'supply_crate', 'wooden_boat', 'wood_fence'],
  craft: ['stall', 'barrel_stack', 'drying_rack', 'haystack'],
}

const filteredPropKinds = computed<TownWorldPropKind[]>(() => {
  if (propCategory.value === 'all') return TOWN_WORLD_PROP_KINDS
  return PROP_CATEGORIES[propCategory.value]
})

const builtHouses = computed(() =>
  (store.activeTown?.decorProps ?? []).filter((p) => isTownBuildingKind(p.kind || '')),
)
const placedDecorProps = computed(() =>
  (store.activeTown?.decorProps ?? []).filter((p) => !isTownBuildingKind(p.kind || '')),
)

// Tab 5: Cross-Save Asset Library (.zip Packs) & Asynchronous Visitors
const uploadingLibrary = ref(false)
const importingPack = ref(false)
const visitorName = ref('')
const visitorOrigin = ref('')
const visitorNote = ref('')
const invitingVisitor = ref(false)

const livePreviewUrl = computed(() => {
  const tid = store.activeTown?.themeId || 'qingyun'
  return renderHd2dPreviewDataUrl(tid, draftTopology.value, draftSeed.value.trim() || 'PREVIEW', 480, 260)
})

const draftTimeFormatted = computed(() => {
  const m = Math.max(0, Math.min(1439, Math.round(draftMinutes.value)))
  const hh = String(Math.floor(m / 60)).padStart(2, '0')
  const mm = String(m % 60).padStart(2, '0')
  return `${hh}:${mm}`
})

watch(
  () => store.worldForgeOpen,
  (open) => {
    if (!open || !store.activeTown) return
    draftTopology.value = store.activeTown.hd2dTopology || 'river_valley'
    draftSeed.value = store.activeTown.seed || ''
    draftWeather.value = store.activeTown.weather === 'rainy' ? 'rainy' : 'sunny'
    draftMinutes.value = Math.round(store.activeTown.minutesOfDay ?? 540)
    void store.refreshAssetLibrary()
    void store.refreshMapTemplates()
  },
)

function templateTitle(tpl: TownMapTemplate): string {
  if (tpl.builtin && tpl.nameKey && store.copy.v4.hd2dMapTemplates[tpl.nameKey]) {
    return store.copy.v4.hd2dMapTemplates[tpl.nameKey].label
  }
  return tpl.name || tpl.id
}

function templateDesc(tpl: TownMapTemplate): string {
  if (tpl.builtin && tpl.nameKey && store.copy.v4.hd2dMapTemplates[tpl.nameKey]) {
    return store.copy.v4.hd2dMapTemplates[tpl.nameKey].desc
  }
  return tpl.description || ''
}

function templatePreviewUrl(tpl: TownMapTemplate): string {
  const tid = store.activeTown?.themeId || tpl.themeId || 'qingyun'
  return renderHd2dPreviewDataUrl(tid, tpl.topology, tpl.seed || 'TPL-1', 280, 150)
}

async function applyWorldTerrain() {
  if (applyingWorld.value) return
  applyingWorld.value = true
  try {
    const ok = await store.updateHd2dWorldSettings({
      hd2dTopology: draftTopology.value,
      seed: draftSeed.value.trim() || store.activeTown?.seed,
      weather: draftWeather.value,
      minutesOfDay: draftMinutes.value,
    })
    if (ok) {
      store.notify(store.copy.v4.hd2dForgeWorldAppliedToast)
    }
  } finally {
    applyingWorld.value = false
  }
}

async function handleApplyTemplate(tpl: TownMapTemplate) {
  if (applyingTemplateId.value) return
  applyingTemplateId.value = tpl.id
  try {
    const res = await store.applyTownMapTemplate(tpl.id, true, false)
    if (res?.ok) {
      draftTopology.value = tpl.topology || draftTopology.value
    }
  } finally {
    applyingTemplateId.value = ''
  }
}

async function handleSaveTemplate() {
  if (!tplName.value.trim() || savingTemplate.value) return
  savingTemplate.value = true
  try {
    const res = await store.saveCurrentAsMapTemplate(tplName.value.trim(), tplDesc.value.trim())
    if (res?.ok) {
      tplName.value = ''
      tplDesc.value = ''
    }
  } finally {
    savingTemplate.value = false
  }
}

function triggerPlacement(kind: TownPropKind) {
  townSound.click()
  const customLabel = isTownBuildingKind(kind) ? draftBuildingName.value.trim() : ''
  store.startHd2dPlacement(kind, customLabel)
  if (customLabel) draftBuildingName.value = ''
}

function beginRename(id: string, currentLabel: string) {
  editingLabelId.value = id
  editingLabelText.value = currentLabel
}

async function commitRename(id: string) {
  if (!editingLabelText.value.trim()) {
    editingLabelId.value = ''
    return
  }
  await store.renameWorldProp(id, editingLabelText.value.trim())
  editingLabelId.value = ''
}

async function handleLibraryFileUpload(category: 'building' | 'prop', e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  uploadingLibrary.value = true
  try {
    const baseName = file.name.replace(/\.[^.]+$/, '') || category
    await store.uploadLibraryAsset({ category, name: baseName, file })
  } finally {
    uploadingLibrary.value = false
    input.value = ''
  }
}

async function handleImportPackZip(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  importingPack.value = true
  try {
    await store.importAssetPackFile(file)
  } finally {
    importingPack.value = false
    input.value = ''
  }
}

async function handleExportPackZip() {
  try {
    const res = await apiBlob('/town/library/packs/export')
    await downloadResponse(res, 'town-asset-pack.zip')
  } catch { /* ignore */ }
}

async function handleInviteVisitor() {
  if (!visitorName.value.trim() || invitingVisitor.value) return
  invitingVisitor.value = true
  try {
    const res = await store.inviteTownVisitor({
      name: visitorName.value.trim(),
      originTown: visitorOrigin.value.trim(),
      note: visitorNote.value.trim(),
    })
    if (res?.ok) {
      visitorName.value = ''
      visitorOrigin.value = ''
      visitorNote.value = ''
    }
  } finally {
    invitingVisitor.value = false
  }
}
</script>

<template>
  <div
    v-if="store.worldForgeOpen && store.activeTown"
    class="town-overlay-backdrop"
    @click.self="store.worldForgeOpen = false"
  >
    <div class="tw-card forge-modal">
      <header class="forge-head">
        <div>
          <h3>{{ store.copy.v4.hd2dForgeTitle }}</h3>
          <p>{{ store.copy.v4.hd2dForgeSub }}</p>
        </div>
        <button data-df-ui="town" class="town-btn town-btn-sm" @click="store.worldForgeOpen = false">
          <TownIcon name="close" :size="15" />
        </button>
      </header>

      <nav class="forge-tabs">
        <button data-df-ui="town" class="forge-tab" :class="{ active: activeTab === 'terrain' }" @click="activeTab = 'terrain'">
          <TownIcon name="compass" :size="14" />
          <span>{{ store.copy.v4.hd2dForgeTabTerrain }}</span>
        </button>
        <button data-df-ui="town" class="forge-tab" :class="{ active: activeTab === 'templates' }" @click="activeTab = 'templates'">
          <TownIcon name="scroll" :size="14" />
          <span>{{ store.copy.v4.hd2dForgeTabTemplates }} ({{ store.mapTemplates.length }})</span>
        </button>
        <button data-df-ui="town" class="forge-tab" :class="{ active: activeTab === 'buildings' }" @click="activeTab = 'buildings'">
          <TownIcon name="home" :size="14" />
          <span>{{ store.copy.v4.hd2dForgeTabBuildings }} ({{ builtHouses.length }})</span>
        </button>
        <button data-df-ui="town" class="forge-tab" :class="{ active: activeTab === 'props' }" @click="activeTab = 'props'">
          <TownIcon name="sparkles" :size="14" />
          <span>{{ store.copy.v4.hd2dForgeTabProps }} ({{ placedDecorProps.length }})</span>
        </button>
        <button data-df-ui="town" class="forge-tab" :class="{ active: activeTab === 'vault' }" @click="activeTab = 'vault'">
          <TownIcon name="users" :size="14" />
          <span>{{ store.copy.v4.hd2dForgeTabVault }}</span>
        </button>
      </nav>

      <div class="forge-body town-scroll">
        <!-- TAB 1: Live HD-2D Terrain Topology, Seed, Weather & Time -->
        <div v-if="activeTab === 'terrain'" class="terrain-grid">
          <div class="terrain-preview-col">
            <img :src="livePreviewUrl" :alt="store.activeTown.name" class="terrain-preview-img" />
            <div class="terrain-preview-caption">
              <strong>{{ store.copy.v4.hd2dTopologies[draftTopology]?.label || draftTopology }}</strong>
              <span>{{ store.copy.v4.hd2dTopologies[draftTopology]?.desc }}</span>
            </div>
          </div>

          <div class="terrain-controls-col">
            <div class="forge-block">
              <span class="forge-label">{{ store.copy.v4.hd2dTopologyLabel }}</span>
              <div class="chip-row">
                <button
                  v-for="topo in hd2dTopologies"
                  :key="topo"
                  data-df-ui="town"
                  class="town-btn town-btn-sm"
                  :class="{ 'town-btn-brass': draftTopology === topo }"
                  @click="draftTopology = topo"
                >
                  {{ store.copy.v4.hd2dTopologies[topo]?.label || topo }}
                </button>
              </div>
            </div>

            <div class="forge-block">
              <span class="forge-label">{{ store.copy.lobbySeedLabel }}</span>
              <div class="seed-row">
                <input v-model="draftSeed" type="text" class="town-input" />
                <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" @click="draftSeed = randomSeedCode()">
                  <TownIcon name="dice" :size="13" />
                  <span>{{ store.copy.lobbyRandomSeed }}</span>
                </button>
              </div>
            </div>

            <div class="forge-block">
              <span class="forge-label">{{ store.copy.v4.hd2dForgeWeatherLabel }}</span>
              <div class="chip-row">
                <button
                  data-df-ui="town"
                  class="town-btn town-btn-sm"
                  :class="{ 'town-btn-brass': draftWeather === 'sunny' }"
                  @click="draftWeather = 'sunny'"
                >
                  <TownIcon name="sun" :size="13" />
                  <span>{{ store.copy.v4.hd2dForgeWeatherSunny }}</span>
                </button>
                <button
                  data-df-ui="town"
                  class="town-btn town-btn-sm"
                  :class="{ 'town-btn-indigo': draftWeather === 'rainy' }"
                  @click="draftWeather = 'rainy'"
                >
                  <TownIcon name="rain" :size="13" />
                  <span>{{ store.copy.v4.hd2dForgeWeatherRainy }}</span>
                </button>
              </div>
            </div>

            <div class="forge-block">
              <div class="forge-label-row">
                <span class="forge-label">{{ store.copy.v4.hd2dForgeTimeLabel }}</span>
                <strong class="time-readout">{{ draftTimeFormatted }}</strong>
              </div>
              <input v-model.number="draftMinutes" type="range" min="0" max="1439" step="15" class="forge-slider" />
            </div>

            <button
              data-df-ui="town"
              class="town-btn town-btn-brass apply-btn"
              :disabled="applyingWorld"
              @click="applyWorldTerrain"
            >
              <TownIcon name="sparkles" :size="15" />
              <span>{{ store.copy.v4.hd2dForgeApplyWorldBtn }}</span>
            </button>
          </div>
        </div>

        <!-- TAB 2: Map Layout Templates (Apply Built-in / Save Edited Map as Template!) -->
        <div v-else-if="activeTab === 'templates'" class="stack-panel">
          <p class="forge-hint">{{ store.copy.v4.hd2dTemplateHint }}</p>

          <div class="template-save-box">
            <div class="template-save-head">
              <span class="forge-label">{{ store.copy.v4.hd2dTemplateSaveTitle }}</span>
              <button
                v-if="builtHouses.length > 0 || placedDecorProps.length > 0"
                data-df-ui="town"
                class="town-btn town-btn-sm town-btn-danger"
                @click="store.clearAllWorldProps()"
              >
                {{ store.copy.v4.hd2dTemplateClearBtn }}
              </button>
            </div>
            <div class="template-save-row">
              <input
                v-model="tplName"
                type="text"
                class="town-input"
                :placeholder="store.copy.v4.hd2dTemplateNamePlaceholder"
              />
              <input
                v-model="tplDesc"
                type="text"
                class="town-input"
                :placeholder="store.copy.v4.hd2dTemplateDescPlaceholder"
              />
              <button
                data-df-ui="town"
                class="town-btn town-btn-sm town-btn-brass"
                :disabled="!tplName.trim() || savingTemplate"
                @click="handleSaveTemplate"
              >
                <TownIcon name="plus" :size="13" />
                <span>{{ store.copy.v4.hd2dTemplateSaveBtn }}</span>
              </button>
            </div>
          </div>

          <div class="template-grid">
            <div v-for="tpl in store.mapTemplates" :key="tpl.id" class="template-card">
              <div class="template-thumb-wrap">
                <img :src="templatePreviewUrl(tpl)" :alt="templateTitle(tpl)" class="template-thumb" />
                <span class="template-badge" :class="{ custom: !tpl.builtin }">
                  {{ tpl.builtin ? store.copy.v4.hd2dTemplateBuiltinTag : store.copy.v4.hd2dTemplateCustomTag }}
                </span>
              </div>
              <div class="template-card-body">
                <strong>{{ templateTitle(tpl) }}</strong>
                <small>{{ templateDesc(tpl) }}</small>
                <div class="template-meta">
                  <span>{{ store.copy.v4.hd2dTopologies[tpl.topology]?.label || tpl.topology }}</span>
                  <span>·</span>
                  <span>{{ store.copy.v4.hd2dTemplateCounts(tpl.buildingCount, tpl.propCount) }}</span>
                </div>
                <div class="template-actions">
                  <button
                    data-df-ui="town"
                    class="town-btn town-btn-sm town-btn-brass"
                    :disabled="applyingTemplateId === tpl.id"
                    @click="handleApplyTemplate(tpl)"
                  >
                    <TownIcon name="sparkles" :size="12" />
                    <span>{{ store.copy.v4.hd2dTemplateApplyBtn }}</span>
                  </button>
                  <button
                    v-if="!tpl.builtin"
                    data-df-ui="town"
                    class="town-btn town-btn-sm town-btn-danger"
                    @click="store.deleteTownMapTemplate(tpl.id)"
                  >
                    {{ store.copy.v4.forgePropRemoveBtn }}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- TAB 3: 12 Native 3D Buildings (Custom Name + Auto AI Location Sync + Rename/Remove) -->
        <div v-else-if="activeTab === 'buildings'" class="stack-panel">
          <p class="forge-hint">{{ store.copy.v4.hd2dForgeBuildHint }}</p>
          <div class="build-name-bar">
            <input
              v-model="draftBuildingName"
              type="text"
              class="town-input"
              :placeholder="store.copy.v4.hd2dBuildCustomNamePlaceholder"
            />
          </div>
          <div class="archetype-grid archetype-grid-3">
            <div v-for="bk in buildingKinds" :key="bk" class="archetype-card">
              <div class="archetype-info">
                <strong>{{ store.copy.v4.forgePropKinds[bk]?.label || bk }}</strong>
                <small>{{ store.copy.v4.forgePropKinds[bk]?.desc }}</small>
              </div>
              <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" @click="triggerPlacement(bk)">
                <TownIcon name="home" :size="13" />
                <span>{{ store.copy.v4.hd2dForgePlaceNowBtn }}</span>
              </button>
            </div>
          </div>

          <div class="forge-block">
            <span class="forge-label">{{ store.copy.v4.hd2dForgeBuiltListTitle }} ({{ builtHouses.length }})</span>
            <p v-if="builtHouses.length === 0" class="forge-empty">{{ store.copy.v4.hd2dForgeBuiltEmpty }}</p>
            <div v-else class="placed-grid">
              <div v-for="h in builtHouses" :key="h.id" class="placed-row">
                <div class="placed-main">
                  <template v-if="editingLabelId === h.id">
                    <input
                      v-model="editingLabelText"
                      type="text"
                      class="town-input rename-inline-input"
                      @keyup.enter="commitRename(h.id)"
                    />
                  </template>
                  <template v-else>
                    <strong>{{ h.label }}</strong>
                    <small>{{ store.copy.v4.forgePropKinds[h.kind || 'build_cottage']?.label }} · ({{ h.x }}, {{ h.y }})</small>
                  </template>
                </div>
                <div class="placed-actions">
                  <button
                    v-if="editingLabelId === h.id"
                    data-df-ui="town"
                    class="town-btn town-btn-sm town-btn-brass"
                    @click="commitRename(h.id)"
                  >
                    OK
                  </button>
                  <button
                    v-else
                    data-df-ui="town"
                    class="town-btn town-btn-sm"
                    @click="beginRename(h.id, h.label)"
                  >
                    {{ store.copy.v4.hd2dPropRenameBtn }}
                  </button>
                  <button data-df-ui="town" class="town-btn town-btn-sm town-btn-danger" @click="store.removeWorldProp(h.id)">
                    {{ store.copy.v4.forgePropRemoveBtn }}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- TAB 4: 20 Native 3D World Props & Night Lights (Categorized Palette) -->
        <div v-else-if="activeTab === 'props'" class="stack-panel">
          <p class="forge-hint">{{ store.copy.v4.hd2dForgePropHint }}</p>
          <div class="chip-row">
            <button data-df-ui="town" class="town-btn town-btn-sm" :class="{ 'town-btn-brass': propCategory === 'all' }" @click="propCategory = 'all'">
              {{ store.copy.v4.hd2dForgePropCatAll }}
            </button>
            <button data-df-ui="town" class="town-btn town-btn-sm" :class="{ 'town-btn-brass': propCategory === 'lights' }" @click="propCategory = 'lights'">
              {{ store.copy.v4.hd2dForgePropCatLights }}
            </button>
            <button data-df-ui="town" class="town-btn town-btn-sm" :class="{ 'town-btn-brass': propCategory === 'civic' }" @click="propCategory = 'civic'">
              {{ store.copy.v4.hd2dForgePropCatCivic }}
            </button>
            <button data-df-ui="town" class="town-btn town-btn-sm" :class="{ 'town-btn-brass': propCategory === 'camp' }" @click="propCategory = 'camp'">
              {{ store.copy.v4.hd2dForgePropCatCamp }}
            </button>
            <button data-df-ui="town" class="town-btn town-btn-sm" :class="{ 'town-btn-brass': propCategory === 'craft' }" @click="propCategory = 'craft'">
              {{ store.copy.v4.hd2dForgePropCatCraft }}
            </button>
          </div>

          <div class="archetype-grid archetype-grid-3">
            <div v-for="pk in filteredPropKinds" :key="pk" class="archetype-card">
              <div class="archetype-info">
                <strong>{{ store.copy.v4.forgePropKinds[pk]?.label || pk }}</strong>
                <small>{{ store.copy.v4.forgePropKinds[pk]?.desc }}</small>
              </div>
              <button data-df-ui="town" class="town-btn town-btn-sm town-btn-green" @click="triggerPlacement(pk)">
                <TownIcon name="sparkles" :size="13" />
                <span>{{ store.copy.v4.hd2dForgePlaceNowBtn }}</span>
              </button>
            </div>
          </div>

          <div class="forge-block">
            <span class="forge-label">{{ store.copy.v4.forgePropPlacedList }} ({{ placedDecorProps.length }})</span>
            <div v-if="placedDecorProps.length > 0" class="placed-grid">
              <div v-for="pp in placedDecorProps" :key="pp.id" class="placed-row">
                <div>
                  <strong>{{ pp.label }}</strong>
                  <small>({{ pp.x }}, {{ pp.y }})</small>
                </div>
                <button data-df-ui="town" class="town-btn town-btn-sm town-btn-danger" @click="store.removeWorldProp(pp.id)">
                  {{ store.copy.v4.forgePropRemoveBtn }}
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- TAB 5: Cross-Save Asset Vault (.zip Packs) & Asynchronous Visitors -->
        <div v-else class="stack-panel">
          <div class="forge-block">
            <span class="forge-label">{{ store.copy.v4.librarySectionTitle }}</span>
            <div class="chip-row">
              <label class="town-btn town-btn-sm town-btn-brass">
                <TownIcon name="plus" :size="12" />
                <span>{{ uploadingLibrary ? '...' : store.copy.v4.libraryUploadBuildingBtn }}</span>
                <input type="file" accept="image/png,image/jpeg,image/webp" hidden :disabled="uploadingLibrary" @change="handleLibraryFileUpload('building', $event)" />
              </label>
              <label class="town-btn town-btn-sm town-btn-green">
                <TownIcon name="plus" :size="12" />
                <span>{{ uploadingLibrary ? '...' : store.copy.v4.libraryUploadPropBtn }}</span>
                <input type="file" accept="image/png,image/jpeg,image/webp" hidden :disabled="uploadingLibrary" @change="handleLibraryFileUpload('prop', $event)" />
              </label>
              <label class="town-btn town-btn-sm town-btn-indigo">
                <span>{{ importingPack ? '...' : store.copy.v4.libraryImportPackBtn }}</span>
                <input type="file" accept=".zip,application/zip" hidden :disabled="importingPack" @change="handleImportPackZip" />
              </label>
              <button data-df-ui="town" class="town-btn town-btn-sm" @click="handleExportPackZip">
                {{ store.copy.v4.libraryExportPackBtn }}
              </button>
            </div>
            <p v-if="store.assetLibraryItems.length === 0" class="forge-empty">
              {{ store.copy.v4.libraryEmptyHint }}
            </p>
            <div v-else class="vault-grid">
              <div v-for="item in store.assetLibraryItems" :key="item.id" class="vault-card">
                <img :src="item.imageUrl" :alt="item.name" class="vault-thumb" />
                <strong>{{ item.name }}</strong>
                <button data-df-ui="town" class="town-btn town-btn-sm town-btn-danger" @click="store.removeLibraryAsset(item.id)">
                  {{ store.copy.v4.forgePropRemoveBtn }}
                </button>
              </div>
            </div>
          </div>

          <div class="forge-block">
            <span class="forge-label">{{ store.copy.v4.forgeVisitorTitle }}</span>
            <div class="visitor-form">
              <input v-model="visitorName" type="text" class="town-input" :placeholder="store.copy.v4.forgeVisitorNamePlaceholder" />
              <input v-model="visitorOrigin" type="text" class="town-input" :placeholder="store.copy.v4.forgeVisitorOriginPlaceholder" />
              <input v-model="visitorNote" type="text" class="town-input" :placeholder="store.copy.v4.forgeVisitorNotePlaceholder" />
              <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" :disabled="invitingVisitor" @click="handleInviteVisitor">
                {{ store.copy.v4.forgeVisitorInviteBtn }}
              </button>
            </div>
            <p v-if="!(store.activeTown.visitors?.length)" class="forge-empty">{{ store.copy.v4.forgeVisitorEmpty }}</p>
            <div v-else class="placed-grid">
              <div v-for="v in store.activeTown.visitors" :key="v.id" class="placed-row">
                <div>
                  <strong>{{ v.name }}</strong>
                  <small>{{ v.originTown }} · {{ store.copy.v4.forgeVisitorDaysLeft(v.daysRemaining) }}</small>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.forge-modal {
  width: min(980px, 95vw);
  max-height: 88vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding: 0;
}

.forge-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 16px 20px 12px;
  border-bottom: 1px solid var(--tw-border-soft);
}

.forge-head h3 {
  margin: 0;
  font-size: 17px;
  color: var(--tw-ink-strong);
}

.forge-head p {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--tw-ink-muted);
}

.forge-tabs {
  display: flex;
  gap: 8px;
  padding: 10px 20px;
  border-bottom: 1px solid var(--tw-border-soft);
  flex-wrap: wrap;
}

.forge-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 12px;
  border-radius: 10px;
  border: 1px solid var(--tw-border-soft);
  background: var(--tw-surface-card);
  color: var(--tw-ink-muted);
  font-size: 12.5px;
  font-weight: 700;
  cursor: pointer;
}

.forge-tab.active {
  background: linear-gradient(180deg, rgba(212, 166, 86, 0.24), rgba(168, 122, 48, 0.14));
  border-color: var(--tw-brass);
  color: var(--tw-ink-strong);
}

.forge-body {
  padding: 18px 20px 22px;
  overflow-y: auto;
  flex: 1;
}

.terrain-grid {
  display: grid;
  grid-template-columns: 360px 1fr;
  gap: 18px;
  align-items: start;
}

@media (max-width: 780px) {
  .terrain-grid {
    grid-template-columns: 1fr;
  }
}

.terrain-preview-col {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.terrain-preview-img {
  width: 100%;
  aspect-ratio: 16 / 9;
  object-fit: cover;
  border-radius: 12px;
  border: 1px solid var(--tw-brass-dim);
}

.terrain-preview-caption {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 8px 10px;
  border-radius: 10px;
  background: var(--tw-surface-card);
  border: 1px solid var(--tw-border-soft);
}

.terrain-preview-caption strong {
  font-size: 13px;
  color: var(--tw-ink-strong);
}

.terrain-preview-caption span {
  font-size: 11.5px;
  color: var(--tw-ink-muted);
}

.terrain-controls-col,
.stack-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.forge-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.forge-label {
  font-size: 12px;
  font-weight: 700;
  color: var(--tw-ink-muted);
}

.forge-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.time-readout {
  font-size: 13px;
  color: var(--tw-brass);
}

.chip-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.seed-row {
  display: flex;
  gap: 8px;
}

.seed-row .town-input,
.build-name-bar .town-input {
  flex: 1;
}

.build-name-bar {
  display: flex;
  gap: 8px;
}

.forge-slider {
  width: 100%;
  accent-color: var(--tw-brass);
}

.apply-btn {
  align-self: flex-start;
}

.forge-hint {
  margin: 0;
  font-size: 12.5px;
  color: var(--tw-ink-muted);
  line-height: 1.5;
}

.forge-empty {
  margin: 0;
  font-size: 12px;
  color: var(--tw-ink-muted);
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px dashed var(--tw-border-soft);
}

.archetype-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(245px, 1fr));
  gap: 10px;
}

.archetype-grid-3 {
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
}

.archetype-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 12px;
  background: var(--tw-surface-card);
  border: 1px solid var(--tw-border-soft);
}

.archetype-info {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.archetype-info strong {
  font-size: 13px;
  color: var(--tw-ink-strong);
}

.archetype-info small {
  font-size: 11px;
  color: var(--tw-ink-muted);
  line-height: 1.35;
}

.template-save-box {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 14px;
  border-radius: 12px;
  background: var(--tw-surface-card);
  border: 1px solid var(--tw-brass-dim);
}

.template-save-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.template-save-row {
  display: grid;
  grid-template-columns: 1fr 1.2fr auto;
  gap: 8px;
}

@media (max-width: 680px) {
  .template-save-row {
    grid-template-columns: 1fr;
  }
}

.template-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(270px, 1fr));
  gap: 12px;
}

.template-card {
  display: flex;
  flex-direction: column;
  border-radius: 12px;
  overflow: hidden;
  background: var(--tw-surface-card);
  border: 1px solid var(--tw-border-soft);
}

.template-thumb-wrap {
  position: relative;
  aspect-ratio: 16 / 9;
  overflow: hidden;
  background: rgba(0, 0, 0, 0.25);
}

.template-thumb {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.template-badge {
  position: absolute;
  top: 8px;
  right: 8px;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 10.5px;
  font-weight: 700;
  background: rgba(15, 23, 42, 0.78);
  color: #f3e8d2;
  border: 1px solid rgba(212, 166, 86, 0.45);
}

.template-badge.custom {
  background: rgba(21, 94, 117, 0.85);
  border-color: rgba(56, 189, 248, 0.55);
}

.template-card-body {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 10px 12px 12px;
  flex: 1;
}

.template-card-body strong {
  font-size: 13.5px;
  color: var(--tw-ink-strong);
}

.template-card-body small {
  font-size: 11.5px;
  color: var(--tw-ink-muted);
  line-height: 1.4;
}

.template-meta {
  display: flex;
  gap: 6px;
  font-size: 11px;
  color: var(--tw-brass);
  font-weight: 600;
  margin-top: 2px;
}

.template-actions {
  display: flex;
  gap: 8px;
  margin-top: auto;
  padding-top: 6px;
}

.placed-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 8px;
}

.placed-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 10px;
  background: var(--tw-surface-card);
  border: 1px solid var(--tw-border-soft);
}

.placed-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
}

.placed-row strong {
  display: block;
  font-size: 12.5px;
  color: var(--tw-ink-strong);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.placed-row small {
  font-size: 11px;
  color: var(--tw-ink-muted);
}

.placed-actions {
  display: flex;
  gap: 6px;
  flex-shrink: 0;
}

.rename-inline-input {
  padding: 4px 8px;
  font-size: 12px;
}

.vault-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
  gap: 10px;
}

.vault-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 8px;
  border-radius: 10px;
  background: var(--tw-surface-card);
  border: 1px solid var(--tw-border-soft);
  text-align: center;
}

.vault-thumb {
  width: 64px;
  height: 64px;
  object-fit: contain;
}

.vault-card strong {
  font-size: 11.5px;
  color: var(--tw-ink-strong);
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.visitor-form {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 8px;
}
</style>
