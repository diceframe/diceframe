<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Heart, TrendingDown, TrendingUp } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfPopover from '@/components/ui/DfPopover.vue'
import { useAppLocale } from '@/lib/i18n'
import {
  clampAffectionPercent,
  resolveBondBadgeVariant,
  resolveBondName,
  resolveBondTierLabel,
  type BondItem,
} from './galHelpers'

interface DeltaToastItem {
  id: string
  name: string
  delta: number
}

const props = withDefaults(defineProps<{
  bonds?: BondItem[]
}>(), {
  bonds: () => [],
})

const { t } = useAppLocale()
const popoverOpen = ref(false)
const deltaToasts = ref<DeltaToastItem[]>([])
const prevScores = new Map<string, number>()
const seenDeltas = new Map<string, number>()
let fadeTimer: ReturnType<typeof setTimeout> | null = null
let toastSeq = 0

const normalizedBonds = computed(() =>
  (props.bonds || [])
    .map(b => ({
      ...b,
      displayName: resolveBondName(b),
      percent: clampAffectionPercent(b.score),
    }))
    .filter(b => Boolean(b.displayName)),
)

function clearFadeTimer() {
  if (fadeTimer !== null) {
    clearTimeout(fadeTimer)
    fadeTimer = null
  }
}

function pushDeltaToasts(items: DeltaToastItem[]) {
  if (!items.length) return
  deltaToasts.value = items
  clearFadeTimer()
  fadeTimer = setTimeout(() => {
    deltaToasts.value = []
    fadeTimer = null
  }, 3000)
}

watch(
  () => props.bonds,
  (list) => {
    const incoming: DeltaToastItem[] = []
    for (const bond of list || []) {
      const name = resolveBondName(bond)
      if (!name) continue
      const key = bond.subject || name
      const score = typeof bond.score === 'number' && Number.isFinite(bond.score) ? bond.score : null
      const explicitDelta = typeof bond.last_delta === 'number' && Number.isFinite(bond.last_delta) ? bond.last_delta : 0

      if (explicitDelta !== 0 && seenDeltas.get(key) !== explicitDelta) {
        seenDeltas.set(key, explicitDelta)
        incoming.push({ id: `d-${++toastSeq}`, name, delta: explicitDelta })
      } else if (score !== null && prevScores.has(key)) {
        const diff = score - (prevScores.get(key) ?? 0)
        if (diff !== 0) {
          incoming.push({ id: `d-${++toastSeq}`, name, delta: diff })
        }
      }

      if (score !== null) prevScores.set(key, score)
      if (explicitDelta === 0) seenDeltas.delete(key)
    }
    if (incoming.length) pushDeltaToasts(incoming)
  },
  { immediate: true, deep: true },
)

onBeforeUnmount(() => {
  clearFadeTimer()
})
</script>

<template>
  <div class="relative flex flex-col items-end gap-2">
    <DfPopover v-model:open="popoverOpen" align="end" width="w-72">
      <template #trigger>
        <DfButton
          size="xs"
          variant="outline"
          class="df-liquid-pill"
          data-testid="gal-affection-trigger"
          :aria-label="t('galAffectionTitle')"
        >
          <Heart class="h-3.5 w-3.5 text-[var(--danger)]" aria-hidden="true" />
          <span class="hidden sm:inline">{{ t('galAffectionTitle') }}</span>
          <span
            v-if="normalizedBonds.length"
            class="font-mono text-[10.5px] text-[var(--text-secondary)]"
          >
            {{ normalizedBonds.length }}
          </span>
        </DfButton>
      </template>

      <div class="p-3 space-y-2.5" data-testid="gal-affection-panel">
        <div class="flex items-center justify-between border-b border-[var(--border-subtle)] pb-2">
          <span class="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--text-primary)]">
            <Heart class="h-3.5 w-3.5 text-[var(--danger)]" aria-hidden="true" />
            <span>{{ t('galAffectionTitle') }}</span>
          </span>
        </div>

        <p v-if="!normalizedBonds.length" class="py-3 text-center text-xs text-[var(--text-muted)]">
          {{ t('galAffectionEmpty') }}
        </p>

        <ul v-else class="space-y-2.5 max-h-64 overflow-y-auto pr-0.5">
          <li
            v-for="bond in normalizedBonds"
            :key="bond.subject || bond.displayName"
            class="space-y-1"
          >
            <div class="flex items-center justify-between gap-2 text-xs">
              <span class="font-medium text-[var(--text-primary)] truncate">{{ bond.displayName }}</span>
              <DfBadge :variant="resolveBondBadgeVariant(bond.tier)" size="sm">
                {{ resolveBondTierLabel(bond.tier, t) }}
              </DfBadge>
            </div>
            <div class="flex items-center gap-2">
              <div class="flex-1 h-1.5 rounded-full bg-[var(--bg-surface-3)] overflow-hidden">
                <div
                  class="h-full rounded-full bg-[var(--accent-strong)] transition-all duration-300"
                  :style="{ width: `${bond.percent}%` }"
                />
              </div>
              <span class="font-mono text-[11px] text-[var(--text-secondary)] tabular-nums shrink-0">
                {{ bond.score ?? 0 }}
              </span>
            </div>
            <p v-if="bond.note" class="text-[11px] text-[var(--text-muted)] leading-snug">
              {{ bond.note }}
            </p>
          </li>
        </ul>
      </div>
    </DfPopover>

    <transition-group
      name="gal-delta-fade"
      tag="div"
      class="flex flex-col items-end gap-1.5 pointer-events-none"
      aria-live="polite"
    >
      <div
        v-for="item in deltaToasts"
        :key="item.id"
        data-testid="gal-affection-delta-toast"
        class="df-liquid-pill rounded-full border border-[var(--border-default)] bg-[var(--glass-bg-strong)] px-3 py-1 text-xs font-semibold inline-flex items-center gap-1.5 shadow-lg"
        :class="item.delta > 0 ? 'text-[var(--success)]' : 'text-[var(--warning)]'"
      >
        <TrendingUp v-if="item.delta > 0" class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <TrendingDown v-else class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span>
          {{ item.delta > 0
            ? t('galAffectionDeltaUp', { name: item.name, delta: item.delta })
            : t('galAffectionDeltaDown', { name: item.name, delta: item.delta }) }}
        </span>
      </div>
    </transition-group>
  </div>
</template>

<style scoped>
.gal-delta-fade-enter-active,
.gal-delta-fade-leave-active {
  transition: opacity 0.3s ease, transform 0.3s ease;
}
.gal-delta-fade-enter-from,
.gal-delta-fade-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}
</style>
