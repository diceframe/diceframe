<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Image as ImageIcon, LocateFixed, RefreshCw, Search } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { errorMessage, hasAccessToken } from '@/api/client'
import {
  mapApi,
  resolveMapBackgroundAsset,
  revokeMapBackgroundAsset,
} from '@/api/modules/map'
import MapBackgroundSettingsModal from '@/features/map/MapBackgroundSettingsModal.vue'
import MapGraph from '@/features/map/MapGraph.vue'
import TravelPanel from '@/features/map/TravelPanel.vue'
import type { MapData, MapLocation } from '@/features/map/types'
import { requestTravelRefresh, travelRefreshSeq } from '@/features/map/travelRefresh'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useGamesStore } from '@/stores/useGamesStore'

const props = withDefaults(defineProps<{
  gameKey: string
  currentScene?: string
  compact?: boolean
  isGm?: boolean
  readonly?: boolean
  players?: PlayerSeat[]
  activeUserId?: string
}>(), {
  currentScene: '',
  compact: false,
  isGm: undefined,
  readonly: false,
  players: undefined,
  activeUserId: '',
})

const emit = defineEmits<{
  traveled: []
}>()

const route = useRoute()
const gamesStore = useGamesStore()
const { t } = useAppLocale()

const graphRef = ref<InstanceType<typeof MapGraph> | null>(null)
const loading = ref(false)
const mapData = ref<MapData | null>(null)
const mapError = ref('')
const search = ref('')
const selectedId = ref('')
const followCurrent = ref(true)
const bgModalOpen = ref(false)
let requestSeq = 0

const effectiveIsGm = computed(() => {
  if (typeof props.isGm === 'boolean') return props.isGm
  const routeUser = String(route.query.user || '').trim()
  const game = gamesStore.games.find(g => g.game_key === props.gameKey)
  if (!routeUser && hasAccessToken()) return true
  if (routeUser && game?.gm_uid) return routeUser === game.gm_uid
  return false
})

const locations = computed<MapLocation[]>(() => mapData.value?.locations || [])

function locationId(loc: MapLocation): string {
  return String(loc.id ?? loc.name ?? '')
}

function sourceLabel(loc: MapLocation): string {
  return loc.source === 'plugin'
    ? (loc.plugin_name || t('mapSourcePlugin'))
    : t('mapSourceLorebook')
}

const normalizedQuery = computed(() => search.value.trim().toLocaleLowerCase())

const filteredLocations = computed<MapLocation[]>(() => {
  if (!normalizedQuery.value) return locations.value
  return locations.value.filter((loc) => {
    const hay = [
      loc.name,
      loc.content,
      loc.description,
      loc.summary,
      ...(loc.keywords || []),
    ].filter(Boolean).join(' ').toLocaleLowerCase()
    return hay.includes(normalizedQuery.value)
  })
})

const highlightedIds = computed<Set<string> | null>(() => {
  if (!normalizedQuery.value) return null
  return new Set(filteredLocations.value.map(locationId))
})

const selectedLocation = computed<MapLocation | null>(() => {
  if (!locations.value.length) return null
  return locations.value.find(l => locationId(l) === selectedId.value)
    || locations.value.find(l => locationId(l) === String(mapData.value?.current_location_id || ''))
    || locations.value[0]
})

const selectedDescription = computed(() =>
  String(selectedLocation.value?.content || selectedLocation.value?.description || selectedLocation.value?.summary || ''),
)

const connectedLocations = computed<MapLocation[]>(() => {
  const refs = selectedLocation.value?.connected_to || []
  return refs
    .map(refToken => locations.value.find(l => locationId(l) === String(refToken) || l.name === String(refToken)))
    .filter((l): l is MapLocation => Boolean(l))
})

function selectLocation(loc: MapLocation) {
  const id = locationId(loc)
  selectedId.value = id
  followCurrent.value = id === String(mapData.value?.current_location_id || '')
}

function selectLocationByRef(refId: string) {
  const found = locations.value.find(l => locationId(l) === refId || l.name === refId)
  if (found) selectedId.value = locationId(found)
}

async function loadMap() {
  const key = props.gameKey
  const seq = ++requestSeq
  if (!key) {
    revokeMapBackgroundAsset(mapData.value)
    mapData.value = null
    mapError.value = ''
    loading.value = false
    return
  }
  loading.value = true
  mapError.value = ''
  try {
    const raw = await mapApi.fetchMap(key)
    const resolved = await resolveMapBackgroundAsset(raw)
    if (seq !== requestSeq) {
      revokeMapBackgroundAsset(resolved)
      return
    }
    revokeMapBackgroundAsset(mapData.value)
    mapData.value = resolved
    mapError.value = ''
    const preferred = String(resolved.current_location_id || '')
    const exists = resolved.locations?.some(l => locationId(l) === selectedId.value)
    if (!exists || followCurrent.value) {
      const cur = resolved.locations?.find(l => locationId(l) === preferred) || resolved.locations?.[0]
      selectedId.value = cur ? locationId(cur) : ''
    }
  } catch (cause) {
    // Keep the last readable map and offer an in-place retry.
    if (seq === requestSeq) mapError.value = errorMessage(cause)
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

function refreshMap() {
  requestTravelRefresh()
}

async function onTraveled() {
  emit('traveled')
  await loadMap()
}

watch(() => props.gameKey, () => {
  followCurrent.value = true
  selectedId.value = ''
  void loadMap()
})
watch(() => props.currentScene, () => { if (props.gameKey) void loadMap() })
watch(travelRefreshSeq, () => { if (props.gameKey) void loadMap() })
onMounted(() => { void loadMap() })
onBeforeUnmount(() => {
  requestSeq += 1
  revokeMapBackgroundAsset(mapData.value)
})
</script>

<template>
  <div :class="compact ? 'space-y-3' : 'grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_340px] gap-4 items-start'">
    <!-- Main Graph Area -->
    <div class="space-y-2.5 min-w-0">
      <div class="flex items-center gap-2" :class="compact ? 'flex-nowrap' : 'flex-wrap'">
        <div class="relative flex-1" :class="compact ? 'min-w-0' : 'min-w-[160px]'">
          <Search class="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-[var(--text-muted)]" />
          <input
            v-model="search"
            type="text"
            :placeholder="t('mapSearchPlaceholder')"
            class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-2.5 text-[16px] sm:text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
          />
        </div>
        <DfButton size="xs" variant="outline" class="shrink-0" :title="t('mapRecenterTitle')" @click="graphRef?.resetView(true)">
          <LocateFixed class="h-3.5 w-3.5" />
          <span v-if="!compact">{{ t('mapRecenter') }}</span>
        </DfButton>
        <DfButton
          v-if="effectiveIsGm && gameKey"
          size="xs"
          variant="outline"
          class="shrink-0"
          :title="t('mapBackgroundManage')"
          @click="bgModalOpen = true"
        >
          <ImageIcon class="h-3.5 w-3.5" />
          <span v-if="!compact">{{ t('mapBackgroundManage') }}</span>
        </DfButton>
        <DfButton v-if="!compact" size="xs" variant="ghost" class="shrink-0" :loading="loading" :title="t('refresh')" @click="refreshMap">
          <RefreshCw class="h-3.5 w-3.5" />
        </DfButton>
      </div>

      <div
        v-if="mapError"
        data-testid="map-error"
        class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-[var(--danger-soft)] px-2.5 py-1.5 text-[11px] text-[var(--danger)]"
      >
        <span>{{ mapError }}</span>
        <DfButton size="xs" variant="outline" :loading="loading" @click="refreshMap">
          <span>{{ t('retry') }}</span>
        </DfButton>
      </div>

      <MapGraph
        ref="graphRef"
        :map="mapData"
        :current-scene="currentScene || mapData?.current_scene"
        :variant="compact ? 'compact' : 'workspace'"
        :selected-location-id="selectedLocation ? locationId(selectedLocation) : ''"
        :highlighted-ids="highlightedIds"
        @location-select="selectLocation"
      />
    </div>

    <!-- Side Panel: Searchable Locations + Detail + Full TravelPanel -->
    <aside class="space-y-3 min-w-0">
      <!-- Location Index (Workspace Mode) -->
      <div
        v-if="!compact && locations.length"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-2.5 space-y-1.5"
      >
        <div class="flex items-center justify-between px-1 text-[11px] font-semibold text-[var(--text-muted)]">
          <span>{{ t('mapLocations') }}</span>
          <span class="tabular-nums">{{ t('mapLocationCount', { count: filteredLocations.length }) }}</span>
        </div>
        <div class="max-h-44 overflow-y-auto space-y-1 pr-0.5">
          <button
            v-for="loc in filteredLocations"
            :key="locationId(loc)"
            type="button"
            class="w-full flex items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-left text-xs transition-colors cursor-pointer"
            :class="selectedLocation && locationId(selectedLocation) === locationId(loc)
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/50 text-[var(--text-primary)]'
              : 'border-transparent hover:bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
            @click="selectLocation(loc)"
          >
            <span class="min-w-0">
              <strong class="block truncate font-medium">{{ loc.name }}</strong>
              <small class="block text-[10px] text-[var(--text-muted)] truncate">{{ sourceLabel(loc) }}</small>
            </span>
            <span
              v-if="locationId(loc) === mapData?.current_location_id"
              class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[10px] font-semibold text-[var(--accent-strong)] shrink-0"
            >{{ t('currentLocationTag') }}</span>
          </button>
          <p v-if="!filteredLocations.length" class="py-3 text-center text-[11px] text-[var(--text-muted)]">
            {{ t('mapNoSearchResults') }}
          </p>
        </div>
      </div>

      <!-- Selected Location Detail Card -->
      <article
        v-if="selectedLocation"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3 space-y-2 text-xs"
      >
        <img
          v-if="selectedLocation.image_url"
          :src="selectedLocation.image_url"
          :alt="selectedLocation.name"
          class="h-28 w-full rounded-lg object-cover border border-[var(--border-subtle)]"
        />
        <div class="flex items-start justify-between gap-2">
          <div class="min-w-0">
            <span class="block text-[10px] uppercase tracking-wider text-[var(--text-muted)]">{{ sourceLabel(selectedLocation) }}</span>
            <strong class="block text-[13px] font-bold text-[var(--text-primary)] truncate">{{ selectedLocation.name }}</strong>
          </div>
          <span
            v-if="locationId(selectedLocation) === mapData?.current_location_id"
            class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[10px] font-semibold text-[var(--accent-strong)] shrink-0"
          >{{ t('mapCurrentLocation') }}</span>
        </div>

        <p class="text-[11.5px] text-[var(--text-secondary)] leading-relaxed">
          {{ selectedDescription || t('mapNoDescription') }}
        </p>

        <div v-if="connectedLocations.length" class="space-y-1 pt-1.5 border-t border-[var(--border-subtle)]">
          <span class="text-[10.5px] font-medium text-[var(--text-muted)]">{{ t('mapConnections') }}</span>
          <div class="flex flex-wrap gap-1">
            <button
              v-for="target in connectedLocations"
              :key="locationId(target)"
              type="button"
              class="px-2 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)] cursor-pointer"
              @click="selectLocation(target); search = ''"
            >{{ target.name }}</button>
          </div>
        </div>

        <div v-if="selectedLocation.keywords?.length" class="space-y-1 pt-1.5 border-t border-[var(--border-subtle)]">
          <span class="text-[10.5px] font-medium text-[var(--text-muted)]">{{ t('mapKeywords') }}</span>
          <div class="flex flex-wrap gap-1">
            <span
              v-for="kw in selectedLocation.keywords"
              :key="kw"
              class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-1)] text-[10.5px] text-[var(--text-muted)]"
            >{{ kw }}</span>
          </div>
        </div>
      </article>

      <!-- Full Travel Panel (Transport, Pace, Duration, Waypoints, Approval) -->
      <TravelPanel
        v-if="gameKey"
        :game-key="gameKey"
        :is-gm="effectiveIsGm"
        :readonly="readonly"
        :players="players"
        :active-user-id="activeUserId"
        :locations="locations"
        :current-location-id="mapData?.current_location_id || ''"
        :selected-ref="selectedLocation ? locationId(selectedLocation) : ''"
        :hide-when-unavailable="compact"
        @select-destination="selectLocationByRef"
        @traveled="onTraveled"
      />
    </aside>

    <!-- Map Background Settings Modal (Built-in / Plugin / Upload / AI Generate) -->
    <MapBackgroundSettingsModal
      :open="bgModalOpen"
      :game-key="gameKey"
      :map="mapData"
      @close="bgModalOpen = false"
      @saved="loadMap"
    />
  </div>
</template>
