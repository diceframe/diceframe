<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Player, TravelRequestRow } from '@/api/types'
import { errorMessage } from '@/api/client'
import { decideTravel, travelOptions } from '@/api/travel'
import { loadMapProjection } from '@/features/maps/mapLoader'
import { useScheduledPoll } from '@/composables/usePollScheduler'
import { useLocale } from '@/composables/useLocale'

/**
 * 待批的旅程，放在 GM 处理其它待办的地方。
 *
 * 玩家按下「申请前往」之后，那张单子原先只存在于地图面板右栏的底部：
 * 不打开地图、不滚到底，GM 就不知道有人在等。而 GM 的注意力本来就在
 * 这个侧栏里——检定裁决、经济账单、健康异常都在这里排队。
 *
 * 这里只做两件事：把待批的那一程说出来，以及批准 / 拒绝。数字全部来自
 * 服务端；批准时服务端会重新计价，所以这里显示的是「申请时的估价」。
 */
const props = withDefaults(defineProps<{
  gameKey: string
  players?: Player[]
}>(), { players: () => [] })
const emit = defineEmits<{ changed: [] }>()

const { t } = useLocale()

const pending = ref<TravelRequestRow | null>(null)
const places = ref<Record<string, string>>({})
const busy = ref(false)
const failure = ref('')
// 一次对局里地点名字只取一次：它在会话中途不会变，而这张卡每 15 秒要问
// 一次服务端「有人申请吗」——不该为了名字再取一遍地图。
let placesAskedFor = ''

const requester = computed(() => {
  const uid = pending.value?.requested_by || ''
  const player = props.players.find(item => item.user_id === uid)
  return player?.character_name || uid
})

function placeName(ref: string): string {
  return places.value[ref] || ref
}

function costLabel(request: TravelRequestRow): string {
  const preview = request.preview
  if (!preview) return ''
  const cost = preview.minutes !== null
    ? t('travelMinutes', { minutes: preview.minutes })
    : preview.estimate
      ? preview.estimate.unit === 'day'
        ? t('travelEstimateDays', { value: preview.estimate.value })
        : t('travelEstimateHours', { value: preview.estimate.value })
      : t('travelUnknownCost')
  return `${cost} · ${t('travelSegments', { count: preview.segments })}`
}

async function loadPlaces(): Promise<void> {
  if (!props.gameKey || placesAskedFor === props.gameKey) return
  placesAskedFor = props.gameKey
  try {
    const map = await loadMapProjection(props.gameKey)
    const names: Record<string, string> = {}
    for (const item of map.locations || []) {
      const ref = String(item.id ?? item.name ?? '')
      if (ref) names[ref] = item.name
    }
    places.value = names
  } catch {
    // 名字是锦上添花：取不到就显示地点 id，申请本身仍然看得懂。
  }
}

async function refresh(): Promise<void> {
  if (!props.gameKey) return
  try {
    const next = await travelOptions(props.gameKey)
    const request = next?.ok && next.request?.status === 'pending' ? next.request : null
    pending.value = request
    if (request) await loadPlaces()
  } catch (cause) {
    failure.value = errorMessage(cause)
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
    pending.value = null
    // 批准会让全队走完这一程：位置、时钟、路上的事实都变了，整局需要重读。
    emit('changed')
    await refresh()
  } catch (cause) {
    failure.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

// 申请是另一个座位写进来的，不会有本页的事件通知它：不问就不会出现。
useScheduledPoll(
  () => { if (!busy.value) void refresh() },
  15_000,
  () => Boolean(props.gameKey),
)

watch(() => props.gameKey, () => {
  pending.value = null
  places.value = {}
  placesAskedFor = ''
  failure.value = ''
  void refresh()
}, { immediate: true })
</script>

<template>
  <details v-if="pending" class="perc gm-perc gm-console-section gm-travel-section" open data-testid="gm-travel-pending">
    <summary>{{ t('travelTitle') }}</summary>
    <div class="gm-travel-body">
      <p class="gm-travel-ask">
        {{ t('travelPending', { name: requester, destination: placeName(pending.destination) }) }}
      </p>
      <p v-if="costLabel(pending)" class="gm-travel-cost">{{ costLabel(pending) }}</p>
      <div class="gm-travel-actions">
        <button type="button" :disabled="busy" @click="decide(true)">{{ t('travelApprove') }}</button>
        <button type="button" :disabled="busy" @click="decide(false)">{{ t('travelReject') }}</button>
      </div>
      <p v-if="failure" class="gm-travel-failure" role="alert">{{ failure }}</p>
    </div>
  </details>
</template>

<style scoped>
.gm-travel-body { display: grid; gap: 6px; }
.gm-travel-ask,
.gm-travel-cost,
.gm-travel-failure { margin: 0; font-size: 12px; }
.gm-travel-cost { opacity: 0.75; }
.gm-travel-failure { color: var(--df-danger-strong); }
.gm-travel-actions { display: flex; gap: 6px; }
.gm-travel-actions button { flex: 1 1 auto; }
</style>
