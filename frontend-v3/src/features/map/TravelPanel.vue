<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ArrowRight, Check, Compass, Footprints, Navigation, Route, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { ApiError, errorMessage } from '@/api/client'
import { gamesApi } from '@/api/modules/games'
import { mapApi } from '@/api/modules/map'
import type { MapLocation, TravelDestination, TravelOptions } from './types'
import { travelRefreshSeq } from './travelRefresh'
import { useAppLocale } from '@/lib/i18n'

interface TravelSeatSummary {
  user_id: string
  character_name?: string
  name?: string
}

const props = withDefaults(defineProps<{
  gameKey: string
  isGm?: boolean
  readonly?: boolean
  locations?: MapLocation[]
  players?: TravelSeatSummary[]
  activeUserId?: string
  currentLocationId?: string
  selectedRef?: string
  hideWhenUnavailable?: boolean
}>(), {
  isGm: false,
  readonly: false,
  locations: () => [],
  players: undefined,
  activeUserId: '',
  currentLocationId: '',
  selectedRef: '',
  hideWhenUnavailable: false,
})

const emit = defineEmits<{
  traveled: []
  'select-destination': [refId: string]
}>()

const { t } = useAppLocale()

const options = ref<TravelOptions | null>(null)
const loading = ref(false)
const busy = ref(false)
const failure = ref('')
const destination = ref('')
const transport = ref('foot')
const pace = ref('normal')
const fetchedPlayers = ref<TravelSeatSummary[]>([])
const selectedActorUid = ref('')

const effectivePlayers = computed<TravelSeatSummary[]>(() => (
  props.players !== undefined ? props.players : fetchedPlayers.value
))
const playerNames = computed(() => {
  const map = new Map<string, string>()
  for (const p of effectivePlayers.value) {
    const uid = String(p.user_id || '').trim()
    if (!uid) continue
    const label = String(p.character_name || p.name || uid).trim() || uid
    map.set(uid, label)
    map.set(`player:${uid}`, label)
  }
  return map
})
const actorSelectOptions = computed(() => effectivePlayers.value.map(p => ({
  value: p.user_id,
  label: String(p.character_name || p.name || p.user_id),
})))

const names = computed(() => new Map(
  props.locations.map(item => [String(item.id ?? item.name ?? ''), item.name]),
))
const rows = computed<TravelDestination[]>(() => options.value?.destinations || [])
const selected = computed(() => rows.value.find(row => row.ref === destination.value) || null)
const pending = computed(() => (options.value?.request?.status === 'pending' ? options.value.request : null))
const rejection = computed(() => (options.value?.request?.status === 'rejected' ? options.value.request : null))
const transports = computed(() => options.value?.transports?.length ? options.value.transports : ['foot'])
const paces = computed(() => options.value?.paces?.length ? options.value.paces : ['normal'])

const halted = computed(() => options.value?.code === 'journey_halted')
const visible = computed(() => !halted.value && (
  !props.hideWhenUnavailable
  || Boolean(options.value?.ok)
  || Boolean(pending.value)
  || Boolean(failure.value)
))
const canSubmit = computed(() => Boolean(
  props.gameKey && !props.readonly && selected.value && destination.value && !loading.value && !busy.value,
))
const canDecide = computed(() => Boolean(
  props.gameKey && !props.readonly && pending.value && !loading.value && !busy.value,
))
const TRAVEL_STATE_CONFLICT_CODES = new Set([
  'TRAVEL_REQUEST_PENDING', 'NO_TRAVEL_REQUEST', 'STALE_TRAVEL_REQUEST',
])
function isStateConflict(cause: unknown): boolean {
  return cause instanceof ApiError && typeof cause.code === 'string'
    && TRAVEL_STATE_CONFLICT_CODES.has(cause.code)
}

function placeName(reference: string): string {
  return names.value.get(reference) || reference
}

function actorName(reference: string): string {
  const raw = String(reference || '').trim()
  if (!raw) return ''
  return playerNames.value.get(raw) || playerNames.value.get(raw.replace(/^player:/, '')) || raw.replace(/^player:/, '')
}

function syncSelectedActor() {
  const list = effectivePlayers.value
  if (!list.length) {
    selectedActorUid.value = props.activeUserId || ''
    return
  }
  if (selectedActorUid.value && list.some(p => p.user_id === selectedActorUid.value)) return
  if (props.activeUserId && list.some(p => p.user_id === props.activeUserId)) {
    selectedActorUid.value = props.activeUserId
    return
  }
  selectedActorUid.value = list[0]?.user_id || ''
}

async function loadPlayersIfNeeded() {
  if (props.players !== undefined || !props.gameKey) return
  const requestGame = props.gameKey
  try {
    const res = await gamesApi.characters(requestGame)
    if (props.gameKey !== requestGame) return
    fetchedPlayers.value = (res?.players || []).map(p => ({
      user_id: String(p.user_id || ''),
      character_name: typeof p.character_name === 'string' ? p.character_name : undefined,
      name: typeof p.name === 'string' ? p.name : undefined,
    })).filter(p => p.user_id)
    syncSelectedActor()
  } catch {
    if (props.gameKey === requestGame) fetchedPlayers.value = []
  }
}

function transportLabel(value: string): string {
  if (value === 'horse') return t('travelHorse')
  if (value === 'foot') return t('travelFoot')
  return value
}

function paceLabel(value: string): string {
  if (value === 'slow') return t('travelSlow')
  if (value === 'fast') return t('travelFast')
  if (value === 'normal') return t('travelNormal')
  return value
}

function markerLabel(marker: string): string {
  if (marker === 'story') return t('travelMarkerStory')
  if (marker === 'safe') return t('travelMarkerSafe')
  return ''
}

function costLabel(row: TravelDestination): string {
  if (row.minutes !== null && row.minutes !== undefined) {
    if (row.minutes >= 60) {
      const h = Math.floor(row.minutes / 60)
      const m = row.minutes % 60
      return m ? t('travelHoursMinutes', { hours: h, minutes: m }) : t('travelEstimateHours', { value: h })
    }
    return t('travelMinutes', { minutes: row.minutes })
  }
  if (!row.estimate) return t('travelUnknownCost')
  return row.estimate.unit === 'day'
    ? t('travelEstimateDays', { value: row.estimate.value })
    : t('travelEstimateHours', { value: row.estimate.value })
}

function pickDestination(refId: string) {
  destination.value = refId
  emit('select-destination', refId)
}

let refreshSeq = 0

async function refresh(refreshOptions: { preserveFailure?: boolean } = {}) {
  if (!props.gameKey) return
  const requestSeq = ++refreshSeq
  const requestGame = props.gameKey
  const requestOrigin = props.currentLocationId
  const requestTransport = transport.value
  const requestPace = pace.value
  const isCurrent = () => requestSeq === refreshSeq
    && props.gameKey === requestGame
    && props.currentLocationId === requestOrigin
    && transport.value === requestTransport
    && pace.value === requestPace
  loading.value = true
  if (!refreshOptions.preserveFailure) failure.value = ''
  try {
    const next = await mapApi.travelOptions(requestGame, {
      transport: requestTransport,
      pace: requestPace,
    })
    if (!isCurrent()) return
    options.value = next
    if (next.ok) {
      if (props.selectedRef && next.destinations.some(r => r.ref === props.selectedRef)) {
        destination.value = props.selectedRef
      } else if (!next.destinations.some(r => r.ref === destination.value)) {
        destination.value = next.destinations[0]?.ref || ''
      }
    }
  } catch (cause) {
    if (!isCurrent()) return
    failure.value = errorMessage(cause)
  } finally {
    if (isCurrent()) loading.value = false
  }
}

async function resyncAfterConflict(gameKey: string, message: string) {
  if (props.gameKey !== gameKey) return
  await refresh({ preserveFailure: true })
  if (props.gameKey === gameKey) failure.value = message
}

async function submitRequest() {
  const gameKey = props.gameKey
  if (!gameKey || props.readonly || !destination.value || busy.value || loading.value) return
  busy.value = true
  failure.value = ''
  try {
    const actorUid = props.isGm ? (selectedActorUid.value || props.activeUserId || effectivePlayers.value[0]?.user_id || '') : ''
    const actorId = actorUid ? (actorUid.startsWith('player:') ? actorUid : `player:${actorUid}`) : undefined
    const res = await mapApi.requestTravel(gameKey, {
      destination: destination.value,
      transport: transport.value,
      pace: pace.value,
      operation_id: `${gameKey}:${destination.value}:${transport.value}:${pace.value}`,
      ...(actorId ? { actor_id: actorId } : {}),
    })
    if (props.gameKey !== gameKey) return
    if (!res.ok) {
      const message = res.error || t('travelFailed')
      if (res.code && TRAVEL_STATE_CONFLICT_CODES.has(res.code)) {
        await resyncAfterConflict(gameKey, message)
      } else {
        failure.value = message
      }
      return
    }
    emit('traveled')
    await refresh()
  } catch (cause) {
    if (props.gameKey !== gameKey) return
    const message = errorMessage(cause)
    if (isStateConflict(cause)) {
      await resyncAfterConflict(gameKey, message)
    } else {
      failure.value = message
    }
  } finally {
    busy.value = false
  }
}

async function decidePending(approve: boolean) {
  const req = pending.value
  const gameKey = props.gameKey
  if (!gameKey || !req || busy.value || loading.value) return
  busy.value = true
  failure.value = ''
  try {
    const res = await mapApi.decideTravel(gameKey, {
      request_id: req.request_id,
      approve,
      reason: approve ? '' : t('travelReject'),
    })
    if (props.gameKey !== gameKey) return
    if (!res.ok) {
      const message = res.error || t('travelFailed')
      if (res.code && TRAVEL_STATE_CONFLICT_CODES.has(res.code)) {
        await resyncAfterConflict(gameKey, message)
      } else {
        failure.value = message
      }
      return
    }
    emit('traveled')
    await refresh()
  } catch (cause) {
    if (props.gameKey !== gameKey) return
    const message = errorMessage(cause)
    if (isStateConflict(cause)) {
      await resyncAfterConflict(gameKey, message)
    } else {
      failure.value = message
    }
  } finally {
    busy.value = false
  }
}

watch(() => props.selectedRef, (refId) => {
  if (refId && rows.value.some(r => r.ref === refId)) destination.value = refId
})
watch(() => [transport.value, pace.value], () => { void refresh() })
watch(() => props.gameKey, (next, prev) => {
  if (next === prev) return
  // Switching games drops the previous game's options and pending approval
  // banner immediately; an older in-flight response can no longer land.
  refreshSeq += 1
  options.value = null
  destination.value = ''
  failure.value = ''
  loading.value = false
  fetchedPlayers.value = []
  selectedActorUid.value = ''
  void loadPlayersIfNeeded()
  void refresh()
})
watch(() => [props.players, props.activeUserId] as const, () => { syncSelectedActor() }, { immediate: true, deep: true })
watch(() => props.currentLocationId, () => { void refresh() })
watch(travelRefreshSeq, () => { void refresh() })
onMounted(() => {
  void loadPlayersIfNeeded()
  void refresh()
})
</script>

<template>
  <section v-if="visible" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3.5 space-y-3 text-xs">
    <header class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[var(--border-subtle)]">
      <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
        <Compass class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('travelTitle') }}</span>
      </div>
      <span v-if="options?.origin" class="text-[11px] text-[var(--text-muted)]">
        {{ t('travelFrom', { place: placeName(options.origin) }) }}
      </span>
    </header>

    <p v-if="loading && !options && !failure" class="text-[var(--text-muted)]">{{ t('loading') }}</p>
    <p v-else-if="options && !options.ok && !pending && !failure" class="text-[var(--text-muted)]">{{ t('travelNoMap') }}</p>

    <template v-if="options?.ok">
      <!-- GM Traveling Seat Picker -->
      <label v-if="isGm && actorSelectOptions.length > 1" class="block space-y-1">
        <span class="text-[10.5px] text-[var(--text-muted)]">{{ t('travelActorLabel') }}</span>
        <DfSelect
          v-model="selectedActorUid"
          size="xs"
          :options="actorSelectOptions"
          :aria-label="t('travelActorLabel')"
          data-testid="travel-actor-select"
        />
      </label>

      <!-- Transport Mode & Pace -->
      <div v-if="rows.length" class="grid grid-cols-2 gap-2">
        <label class="space-y-1">
          <span class="text-[10.5px] text-[var(--text-muted)] inline-flex items-center gap-1">
            <Footprints class="h-3 w-3" />{{ t('travelTransport') }}
          </span>
          <DfSelect v-model="transport" size="xs" :aria-label="t('travelTransport')">
            <option v-for="item in transports" :key="item" :value="item">{{ transportLabel(item) }}</option>
          </DfSelect>
        </label>
        <label class="space-y-1">
          <span class="text-[10.5px] text-[var(--text-muted)]">{{ t('travelPace') }}</span>
          <DfSelect v-model="pace" size="xs" :aria-label="t('travelPace')">
            <option v-for="item in paces" :key="item" :value="item">{{ paceLabel(item) }}</option>
          </DfSelect>
        </label>
      </div>

      <!-- Reachable Destinations List -->
      <ul v-if="rows.length" class="space-y-1.5 max-h-52 overflow-y-auto pr-0.5">
        <li v-for="row in rows" :key="row.ref">
          <button
            type="button"
            class="w-full text-left rounded-lg border px-2.5 py-2 transition-colors cursor-pointer space-y-1"
            :class="row.ref === destination
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/50'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--border-default)]'"
            @click="pickDestination(row.ref)"
          >
            <div class="flex items-center justify-between gap-2">
              <span class="font-medium text-[var(--text-primary)] inline-flex items-center gap-1.5 min-w-0">
                <span class="truncate">{{ placeName(row.ref) }}</span>
                <span
                  v-if="markerLabel(row.marker)"
                  class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[10px] text-[var(--accent-strong)] shrink-0"
                >{{ markerLabel(row.marker) }}</span>
              </span>
              <span class="text-right shrink-0">
                <strong class="block text-[11.5px] text-[var(--accent-strong)] tabular-nums">{{ costLabel(row) }}</strong>
                <span class="block text-[10px] text-[var(--text-muted)]">{{ t('travelSegments', { count: row.segments }) }}</span>
              </span>
            </div>
            <!-- Waypoints / Route Path -->
            <div v-if="row.route?.length > 1" class="flex flex-wrap items-center gap-1 text-[10.5px] text-[var(--text-muted)] pt-0.5">
              <Route class="h-3 w-3 shrink-0 opacity-70" />
              <template v-for="(wp, wi) in row.route" :key="`${row.ref}-wp-${wi}`">
                <span class="truncate max-w-[110px]">{{ placeName(wp) }}</span>
                <ArrowRight v-if="wi < row.route.length - 1" class="h-2.5 w-2.5 shrink-0 opacity-60" />
              </template>
            </div>
          </button>
        </li>
      </ul>
      <p v-else class="text-[var(--text-muted)]">{{ t('travelNoMap') }}</p>

      <!-- Unreachable Notice -->
      <p v-if="options.unreachable?.length" class="text-[11px] text-[var(--text-muted)]">
        {{ t('travelUnreachable', { places: options.unreachable.map(placeName).join(' · ') }) }}
      </p>
    </template>

    <!-- Pending Travel Approval Banner (visible even when GM has no seat on the map) -->
    <div v-if="pending" data-testid="travel-pending-banner" class="rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] p-3 space-y-2">
      <p class="text-[var(--text-primary)] font-medium">
        {{ t('travelPending', { name: actorName(pending.requested_by), destination: placeName(pending.destination) }) }}
      </p>
      <p class="text-[11px] text-[var(--text-secondary)]">
        {{ transportLabel(pending.transport) }} · {{ paceLabel(pending.pace) }}
        <template v-if="pending.preview"> · {{ costLabel(pending.preview) }}</template>
      </p>
      <div v-if="isGm" class="flex items-center gap-2">
        <DfButton size="xs" variant="primary" data-testid="travel-approve-btn" :loading="busy" :disabled="!canDecide" @click="decidePending(true)">
          <Check class="h-3.5 w-3.5" /><span>{{ t('travelApprove') }}</span>
        </DfButton>
        <DfButton size="xs" variant="outline" data-testid="travel-reject-btn" :disabled="!canDecide" @click="decidePending(false)">
          <X class="h-3.5 w-3.5" /><span>{{ t('travelReject') }}</span>
        </DfButton>
      </div>
    </div>

    <p v-else-if="rejection" class="rounded-lg bg-[var(--bg-surface-1)] px-2.5 py-1.5 text-[11px] text-[var(--text-muted)]">
      {{ t('travelRejected', { reason: rejection.reason || '—' }) }}
    </p>

    <DfButton
      v-if="options?.ok && selected && !pending"
      size="xs"
      variant="primary"
      class="w-full"
      data-testid="travel-submit-btn"
      :loading="busy"
      :disabled="!canSubmit"
      @click="submitRequest"
    >
      <Navigation class="h-3.5 w-3.5" />
      <span>{{ isGm ? t('travelGo') : t('travelAsk') }}</span>
    </DfButton>

    <div
      v-if="failure"
      data-testid="travel-error"
      class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-[var(--danger-soft)] px-2.5 py-1.5 text-[var(--danger)]"
    >
      <span>{{ failure }}</span>
      <DfButton size="xs" variant="outline" :loading="loading" @click="refresh()">
        <span>{{ t('retry') }}</span>
      </DfButton>
    </div>
  </section>
</template>
