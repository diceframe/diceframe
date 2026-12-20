<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ArrowRight, Check, Compass, Footprints, Navigation, Route, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { errorMessage } from '@/api/client'
import { mapApi } from '@/api/modules/map'
import type { MapLocation, TravelDestination, TravelOptions } from './types'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  gameKey: string
  isGm?: boolean
  locations?: MapLocation[]
  currentLocationId?: string
  selectedRef?: string
  hideWhenUnavailable?: boolean
}>(), {
  isGm: false,
  locations: () => [],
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
const visible = computed(() => !halted.value && (!props.hideWhenUnavailable || Boolean(options.value?.ok)))

function placeName(reference: string): string {
  return names.value.get(reference) || reference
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

async function refresh() {
  if (!props.gameKey) return
  loading.value = true
  failure.value = ''
  try {
    const next = await mapApi.travelOptions(props.gameKey, { transport: transport.value, pace: pace.value })
    options.value = next
    if (next.ok) {
      if (props.selectedRef && next.destinations.some(r => r.ref === props.selectedRef)) {
        destination.value = props.selectedRef
      } else if (!next.destinations.some(r => r.ref === destination.value)) {
        destination.value = next.destinations[0]?.ref || ''
      }
    }
  } catch (cause) {
    failure.value = errorMessage(cause)
  } finally {
    loading.value = false
  }
}

async function submitRequest() {
  if (!props.gameKey || !destination.value || busy.value) return
  busy.value = true
  failure.value = ''
  try {
    const res = await mapApi.requestTravel(props.gameKey, {
      destination: destination.value,
      transport: transport.value,
      pace: pace.value,
      operation_id: `${props.gameKey}:${destination.value}:${transport.value}:${pace.value}`,
    })
    if (!res.ok) failure.value = res.error || t('travelFailed')
    else emit('traveled')
    await refresh()
  } catch (cause) {
    failure.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function decidePending(approve: boolean) {
  const req = pending.value
  if (!props.gameKey || !req || busy.value) return
  busy.value = true
  failure.value = ''
  try {
    const res = await mapApi.decideTravel(props.gameKey, {
      request_id: req.request_id,
      approve,
      reason: approve ? '' : t('travelReject'),
    })
    if (!res.ok) failure.value = res.error || t('travelFailed')
    else emit('traveled')
    await refresh()
  } catch (cause) {
    failure.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

watch(() => props.selectedRef, (refId) => {
  if (refId && rows.value.some(r => r.ref === refId)) destination.value = refId
})
watch(() => [transport.value, pace.value], () => { void refresh() })
watch(() => [props.gameKey, props.currentLocationId], () => { void refresh() })
onMounted(() => { void refresh() })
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

    <p v-if="loading && !options" class="text-[var(--text-muted)]">{{ t('loading') }}</p>
    <p v-else-if="options && !options.ok" class="text-[var(--text-muted)]">{{ t('travelNoMap') }}</p>

    <template v-else-if="options?.ok">
      <!-- Transport Mode & Pace -->
      <div v-if="rows.length" class="grid grid-cols-2 gap-2">
        <label class="space-y-1">
          <span class="text-[10.5px] text-[var(--text-muted)] inline-flex items-center gap-1">
            <Footprints class="h-3 w-3" />{{ t('travelTransport') }}
          </span>
          <select v-model="transport" class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs">
            <option v-for="item in transports" :key="item" :value="item">{{ transportLabel(item) }}</option>
          </select>
        </label>
        <label class="space-y-1">
          <span class="text-[10.5px] text-[var(--text-muted)]">{{ t('travelPace') }}</span>
          <select v-model="pace" class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs">
            <option v-for="item in paces" :key="item" :value="item">{{ paceLabel(item) }}</option>
          </select>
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

      <!-- Pending Travel Approval Banner -->
      <div v-if="pending" class="rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] p-3 space-y-2">
        <p class="text-[var(--text-primary)] font-medium">
          {{ t('travelPending', { name: placeName(pending.requested_by), destination: placeName(pending.destination) }) }}
        </p>
        <p class="text-[11px] text-[var(--text-secondary)]">
          {{ transportLabel(pending.transport) }} · {{ paceLabel(pending.pace) }}
          <template v-if="pending.preview"> · {{ costLabel(pending.preview) }}</template>
        </p>
        <div v-if="isGm" class="flex items-center gap-2">
          <DfButton size="xs" variant="primary" :loading="busy" @click="decidePending(true)">
            <Check class="h-3.5 w-3.5" /><span>{{ t('travelApprove') }}</span>
          </DfButton>
          <DfButton size="xs" variant="outline" :disabled="busy" @click="decidePending(false)">
            <X class="h-3.5 w-3.5" /><span>{{ t('travelReject') }}</span>
          </DfButton>
        </div>
      </div>

      <p v-else-if="rejection" class="rounded-lg bg-[var(--bg-surface-1)] px-2.5 py-1.5 text-[11px] text-[var(--text-muted)]">
        {{ t('travelRejected', { reason: rejection.reason || '—' }) }}
      </p>

      <DfButton
        v-if="selected && !pending"
        size="xs"
        variant="primary"
        class="w-full"
        :loading="busy"
        @click="submitRequest"
      >
        <Navigation class="h-3.5 w-3.5" />
        <span>{{ isGm ? t('travelGo') : t('travelAsk') }}</span>
      </DfButton>

      <p v-if="failure" class="rounded-lg bg-[var(--danger-soft)] px-2.5 py-1.5 text-[var(--danger)]">{{ failure }}</p>
    </template>
  </section>
</template>
