<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ArrowForwardOutline, CheckmarkOutline, CloseOutline } from '@vicons/ionicons5'
import { NIcon } from 'naive-ui'
import type { MapLocation, TravelDestination, TravelOptions } from '@/api/types'
import { errorMessage } from '@/api/client'
import { decideTravel, requestTravel, travelOptions } from '@/api/travel'
import { useLocale } from '@/composables/useLocale'

/**
 * 旅程面板：选点、看时长、申请。
 *
 * 面板本身不做任何判断：可达性、分钟数、段数全部来自服务端。它能做的
 * 只有"把玩家想去的那个地方报上去"，以及让 GM 批准或拒绝。
 *
 * 批准会推进全队的时钟，所以玩家按下按钮得到的是一张待批单，不是位移。
 */
const props = withDefaults(defineProps<{
  gameKey: string
  isGm?: boolean
  locations?: MapLocation[]
  currentLocationId?: string
  /**
   * Render nothing at all where the panel is one block among others rather
   * than a destination of its own (the scene panel).  The map workspace keeps
   * the default: there the panel *is* the section, so "this map does not take
   * part in journeys" is worth a line.  Anywhere else it is furniture.
   */
  hideWhenUnavailable?: boolean
}>(), { isGm: false, locations: () => [], currentLocationId: '', hideWhenUnavailable: false })

const { t } = useLocale()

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
const pending = computed(() => (
  options.value?.request?.status === 'pending' ? options.value.request : null
))
const rejection = computed(() => (
  options.value?.request?.status === 'rejected' ? options.value.request : null
))
const transports = computed(() => options.value?.transports || ['foot'])
const paces = computed(() => options.value?.paces || ['normal'])

// Nothing is known until the server answers, so a panel that hides "no journey
// here" also hides while it is still asking -- otherwise the placeholder shows
// up and disappears on maps that never had a journey to offer.
// A halted journey refuses ordinary travel with `journey_halted`: the scene
// card owns the way forward, so this panel hides completely (not just in the
// scene panel) rather than offering an option the server will refuse.
const halted = computed(() => options.value?.code === 'journey_halted')
const visible = computed(() => !halted.value
  && (!props.hideWhenUnavailable || Boolean(options.value?.ok)))

function placeName(reference: string): string {
  return names.value.get(reference) || reference
}

function transportLabel(value: string): string {
  return value === 'horse' ? t('travelHorse') : t('travelFoot')
}

function paceLabel(value: string): string {
  if (value === 'slow') return t('travelSlow')
  if (value === 'fast') return t('travelFast')
  return t('travelNormal')
}

function markerLabel(marker: string): string {
  if (marker === 'story') return t('travelMarkerStory')
  if (marker === 'safe') return t('travelMarkerSafe')
  return ''
}

function costLabel(row: TravelDestination): string {
  // An un-walked road arrives without a number on purpose: say what can be
  // said ("about three days") rather than invent a minute count.
  if (row.minutes !== null) return t('travelMinutes', { minutes: row.minutes })
  const estimate = row.estimate
  if (!estimate) return t('travelUnknownCost')
  return estimate.unit === 'day'
    ? t('travelEstimateDays', { value: estimate.value })
    : t('travelEstimateHours', { value: estimate.value })
}

async function refresh(): Promise<void> {
  if (!props.gameKey) return
  loading.value = true
  failure.value = ''
  try {
    const next = await travelOptions(props.gameKey, { transport: transport.value, pace: pace.value })
    options.value = next
    if (next.ok) {
      if (!rows.value.some(row => row.ref === destination.value)) {
        destination.value = rows.value[0]?.ref || ''
      }
    }
  } catch (cause) {
    failure.value = errorMessage(cause)
  } finally {
    loading.value = false
  }
}

async function ask(): Promise<void> {
  if (!props.gameKey || !destination.value || busy.value) return
  busy.value = true
  failure.value = ''
  try {
    const result = await requestTravel(props.gameKey, {
      destination: destination.value,
      transport: transport.value,
      pace: pace.value,
      operation_id: `${props.gameKey}:${destination.value}:${transport.value}:${pace.value}`,
    })
    if (!result.ok) failure.value = result.error || t('travelFailed')
    await refresh()
  } catch (cause) {
    failure.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function decide(approve: boolean): Promise<void> {
  const request = pending.value
  if (!props.gameKey || !request || busy.value) return
  busy.value = true
  failure.value = ''
  try {
    const result = await decideTravel(props.gameKey, {
      request_id: request.request_id,
      approve,
      reason: approve ? '' : t('travelReject'),
    })
    if (!result.ok) failure.value = result.error || t('travelFailed')
    await refresh()
  } catch (cause) {
    failure.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

watch(() => [transport.value, pace.value], () => { void refresh() })
watch(() => props.gameKey, () => { void refresh() })
onMounted(() => { void refresh() })
</script>

<template>
  <section v-if="visible" class="travel-panel" :aria-label="t('travelTitle')">
    <header class="travel-head">
      <h4>{{ t('travelTitle') }}</h4>
      <span v-if="options?.origin" class="travel-origin">
        {{ t('travelFrom', { place: placeName(options.origin) }) }}
      </span>
    </header>

    <p v-if="loading && !options" class="muted">{{ t('travelTitle') }}…</p>
    <p v-else-if="options && !options.ok" class="muted">{{ t('travelNoMap') }}</p>

    <template v-else-if="options?.ok">
      <div v-if="rows.length" class="travel-modes">
        <label>
          <span>{{ t('travelTransport') }}</span>
          <select v-model="transport">
            <option v-for="item in transports" :key="item" :value="item">{{ transportLabel(item) }}</option>
          </select>
        </label>
        <label>
          <span>{{ t('travelPace') }}</span>
          <select v-model="pace">
            <option v-for="item in paces" :key="item" :value="item">{{ paceLabel(item) }}</option>
          </select>
        </label>
      </div>

      <ul v-if="rows.length" class="travel-list">
        <li v-for="row in rows" :key="row.ref">
          <button
            type="button"
            :class="['travel-row', { active: row.ref === destination }]"
            @click="destination = row.ref"
          >
            <span class="travel-row-name">
              {{ placeName(row.ref) }}
              <em v-if="markerLabel(row.marker)" class="travel-marker">{{ markerLabel(row.marker) }}</em>
            </span>
            <span class="travel-row-cost">
              {{ costLabel(row) }}
              <small>{{ t('travelSegments', { count: row.segments }) }}</small>
            </span>
          </button>
        </li>
      </ul>
      <p v-else class="muted">{{ t('travelNoMap') }}</p>

      <p v-if="options.unreachable.length" class="travel-unreachable">
        {{ t('travelUnreachable', {
          places: options.unreachable.map(placeName).join(' · '),
        }) }}
      </p>

      <div v-if="pending" class="travel-pending">
        <p>
          {{ t('travelPending', {
            name: placeName(pending.requested_by),
            destination: placeName(pending.destination),
          }) }}
        </p>
        <div v-if="isGm" class="travel-pending-actions">
          <button type="button" class="travel-approve" :disabled="busy" @click="decide(true)">
            <NIcon :component="CheckmarkOutline" />{{ t('travelApprove') }}
          </button>
          <button type="button" class="travel-decline" :disabled="busy" @click="decide(false)">
            <NIcon :component="CloseOutline" />{{ t('travelReject') }}
          </button>
        </div>
      </div>

      <p v-else-if="rejection" class="travel-rejected">
        {{ t('travelRejected', { reason: rejection.reason || '—' }) }}
      </p>

      <button
        v-if="selected && !pending"
        type="button"
        class="travel-go"
        :disabled="busy"
        @click="ask"
      >
        <NIcon :component="ArrowForwardOutline" />
        {{ isGm ? t('travelGo') : t('travelAsk') }}
      </button>

      <p v-if="failure" class="travel-failure">{{ failure }}</p>
    </template>
  </section>
</template>

<style scoped>
.travel-panel {
  display: grid;
  gap: 10px;
  padding: 12px;
  border: 1px solid var(--border-subtle, rgba(0, 0, 0, 0.12));
  border-radius: 10px;
  background: var(--surface-raised, rgba(255, 255, 255, 0.6));
}
.travel-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}
.travel-head h4 {
  margin: 0;
  font-size: 0.95rem;
}
.travel-origin {
  font-size: 0.78rem;
  opacity: 0.7;
}
.travel-modes {
  display: flex;
  gap: 8px;
  font-size: 0.78rem;
}
.travel-modes label {
  display: grid;
  gap: 2px;
}
.travel-modes select {
  font: inherit;
  padding: 2px 4px;
}
.travel-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 4px;
  max-height: 220px;
  overflow-y: auto;
}
.travel-row {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.travel-row:hover {
  background: var(--surface-hover, rgba(0, 0, 0, 0.04));
}
.travel-row.active {
  border-color: var(--accent, #b45309);
  background: var(--surface-selected, rgba(180, 83, 9, 0.08));
}
.travel-row-name {
  display: flex;
  align-items: baseline;
  gap: 6px;
  font-size: 0.85rem;
}
.travel-marker {
  font-style: normal;
  font-size: 0.7rem;
  opacity: 0.65;
}
.travel-row-cost {
  display: grid;
  justify-items: end;
  font-size: 0.78rem;
  white-space: nowrap;
}
.travel-row-cost small {
  font-size: 0.68rem;
  opacity: 0.6;
}
.travel-unreachable,
.travel-rejected,
.travel-failure {
  margin: 0;
  font-size: 0.75rem;
  opacity: 0.75;
}
.travel-pending {
  display: grid;
  gap: 6px;
  padding: 8px;
  border-radius: 8px;
  background: var(--surface-note, rgba(0, 0, 0, 0.05));
  font-size: 0.78rem;
}
.travel-pending p {
  margin: 0;
}
.travel-pending-actions {
  display: flex;
  gap: 6px;
}
.travel-pending-actions button,
.travel-go {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  border: 1px solid var(--border-subtle, rgba(0, 0, 0, 0.16));
  border-radius: 8px;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 0.78rem;
  cursor: pointer;
}
.travel-approve {
  border-color: var(--accent, #b45309);
}
.travel-go {
  justify-self: start;
  background: var(--accent, #b45309);
  color: #fff;
  border-color: transparent;
}
.travel-pending-actions button:disabled,
.travel-go:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
