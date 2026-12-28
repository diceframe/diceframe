<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Brain, FileOutput } from 'lucide-vue-next'
import type { PlayViewerQuery } from '@/api/modules/games'
import { coc7Api, type Coc7CarryoverExport, type Coc7SanityStatus } from '@/api/modules/coc7'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  gameKey: string
  activeUserId?: string
  viewerQuery?: PlayViewerQuery
  refreshVersion?: number
  enabled?: boolean
}>(), {
  enabled: false,
})

const { t } = useAppLocale()
function conditionLabel(state: string) {
  switch (state) {
    case 'temporary_insanity': return t('coc7TemporaryInsanity')
    case 'indefinite_insanity': return t('coc7IndefiniteInsanity')
    case 'permanent_insanity': return t('coc7PermanentInsanity')
    default: return t('coc7OtherCondition')
  }
}

function categoryLabel(category: string) {
  switch (category) {
    case 'investigation_grants': return t('coc7OmitEvidence')
    case 'private_notes': return t('coc7OmitNotes')
    case 'hypotheses': return t('coc7OmitHypotheses')
    case 'scenario_flags': return t('coc7OmitFlags')
    case 'scenario_inventory_secrets': return t('coc7OmitInventory')
    case 'active_round_state': return t('coc7OmitRound')
    default: return t('coc7OmitOther')
  }
}

const sanityMap = ref<Record<string, Coc7SanityStatus>>({})
const carryoverOpen = ref(false)
const carryoverData = ref<Coc7CarryoverExport | null>(null)
const carryoverBusy = ref(false)
let epoch = 0
let unmounted = false

const activeSanity = computed<Coc7SanityStatus | null>(() => {
  if (props.activeUserId) {
    return sanityMap.value[props.activeUserId] ?? null
  }
  const first = Object.values(sanityMap.value)[0]
  return first ?? null
})

const dailyLossPercent = computed(() => {
  const s = activeSanity.value
  if (!s || s.indefinite_threshold <= 0) return 0
  return Math.min(100, Math.round((s.daily_loss / s.indefinite_threshold) * 100))
})

async function refresh() {
  if (!props.enabled || !props.gameKey) {
    sanityMap.value = {}
    return
  }
  const myEpoch = ++epoch
  try {
    const res = await coc7Api.getStatus(props.gameKey, props.viewerQuery)
    if (unmounted || myEpoch !== epoch) return
    sanityMap.value = res.coc7?.sanity || {}
  } catch {
    if (unmounted || myEpoch !== epoch) return
    sanityMap.value = {}
  }
}

async function openCarryover() {
  const uid = activeSanity.value?.actor_uid || props.activeUserId
  if (!uid || !props.gameKey || carryoverBusy.value) return
  const myEpoch = epoch
  carryoverBusy.value = true
  try {
    const res = await coc7Api.getCarryover(props.gameKey, uid, props.viewerQuery)
    if (!unmounted && myEpoch === epoch && res.ok) {
      carryoverData.value = res.carryover
      carryoverOpen.value = true
    }
  } catch {
    // Swallow network errors cleanly without leaving stale modal state.
  } finally {
    if (!unmounted && myEpoch === epoch) carryoverBusy.value = false
  }
}

watch(
  [() => props.enabled, () => props.gameKey, () => props.activeUserId, () => props.viewerQuery?.user],
  () => {
    epoch += 1
    sanityMap.value = {}
    carryoverOpen.value = false
    carryoverData.value = null
    carryoverBusy.value = false
    void refresh()
  },
  { immediate: true },
)

watch(() => props.refreshVersion, (n, p) => {
  if (n !== undefined && n !== p) void refresh()
})

onBeforeUnmount(() => {
  unmounted = true
  epoch += 1
})
</script>

<template>
  <section
    v-if="enabled && activeSanity"
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 overflow-hidden text-xs"
    data-testid="coc7-status-panel"
  >
    <div class="px-3 py-2 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2">
      <span class="inline-flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
        <Brain class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('coc7SanityStatusTitle') }}</span>
      </span>
      <span class="font-mono text-[11px] text-[var(--text-muted)]">
        {{ activeSanity.sanity }}/{{ activeSanity.max_sanity }}
      </span>
    </div>

    <div class="p-3 space-y-2">
      <div class="flex items-center justify-between gap-2 text-[11px]">
        <span class="text-[var(--text-secondary)]">
          {{ t('coc7DailyLossLabel', { day: activeSanity.game_day }) }}
        </span>
        <span class="font-mono text-[var(--text-primary)]">
          {{ activeSanity.daily_loss }} / {{ activeSanity.indefinite_threshold }}
        </span>
      </div>
      <div class="h-1.5 rounded-full bg-[var(--bg-canvas)] overflow-hidden">
        <div
          class="h-full rounded-full transition-all"
          :class="dailyLossPercent >= 100 ? 'bg-[var(--danger)]' : 'bg-[var(--warning)]'"
          :style="{ width: `${dailyLossPercent}%` }"
        />
      </div>

      <div v-if="activeSanity.madness_state !== 'sane'" class="text-[11px] font-medium text-[var(--danger)]" data-testid="coc7-madness-state">
        {{ t('coc7MadnessStateLabel', { state: conditionLabel(activeSanity.madness_state) }) }}
      </div>

      <div v-if="activeSanity.phobias.length || activeSanity.manias.length" class="flex flex-wrap gap-1">
        <span
          v-for="p in activeSanity.phobias"
          :key="`p-${p}`"
          class="px-1.5 py-0.5 rounded bg-[var(--warning-soft)] text-[10.5px] text-[var(--warning)]"
        >{{ p }}</span>
        <span
          v-for="m in activeSanity.manias"
          :key="`m-${m}`"
          class="px-1.5 py-0.5 rounded bg-[var(--info-soft)] text-[10.5px] text-[var(--info)]"
        >{{ m }}</span>
      </div>

      <div class="pt-1 flex justify-end">
        <DfButton
          size="sm"
          variant="outline"
          :disabled="carryoverBusy"
          data-testid="coc7-carryover-btn"
          @click="openCarryover"
        >
          <FileOutput class="h-3.5 w-3.5 mr-1" />
          {{ t('coc7CarryoverExportBtn') }}
        </DfButton>
      </div>
    </div>

    <DfModal v-model:open="carryoverOpen" :title="t('coc7CarryoverModalTitle')" size="md">
      <div v-if="carryoverData" class="space-y-3 text-xs">
        <p class="text-[var(--text-secondary)]">{{ t('coc7CarryoverSummaryHint') }}</p>
        <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 space-y-1">
          <div class="font-semibold text-[var(--text-primary)]">{{ t('coc7CarryoverStrippedTitle') }}</div>
          <div class="text-[11px] text-[var(--text-muted)]">
            {{ carryoverData.stripped_categories.map(categoryLabel).join(' · ') }}
          </div>
        </div>
      </div>
    </DfModal>
  </section>
</template>
