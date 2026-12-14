<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Volume2, VolumeX } from 'lucide-vue-next'
import { polyGeometryForSides, type FacetShade } from '@/lib/polyhedron'
import { isDiceSoundMuted, playDiceRollSound, setDiceSoundMuted, type DiceSoundOutcome } from '@/lib/diceSound'

const props = withDefaults(defineProps<{
  rolls: number[]
  sides?: number
  outcome?: DiceSoundOutcome
  animate?: boolean
}>(), { sides: 20, outcome: 'normal', animate: true })

const muted = ref(isDiceSoundMuted())
const rolling = ref(false)
const displayValues = ref<number[]>([...props.rolls])
let timer: number | null = null

const geo = computed(() => polyGeometryForSides(props.sides))

const SHADE_OPACITY: Record<FacetShade, number> = {
  top: 0.28,
  light: 0.18,
  center: 0.1,
  mid: 0.04,
  dark: 0.22,
  deep: 0.38,
}

function shadeFill(shade: FacetShade): string {
  if (shade === 'top' || shade === 'light' || shade === 'center') {
    return `rgba(255, 255, 255, ${SHADE_OPACITY[shade]})`
  }
  return `rgba(0, 0, 0, ${SHADE_OPACITY[shade]})`
}

function toggleMute() {
  muted.value = !muted.value
  setDiceSoundMuted(muted.value)
}

function triggerRoll() {
  if (timer) window.clearInterval(timer)
  if (!props.rolls.length) {
    displayValues.value = []
    return
  }
  if (!props.animate) {
    displayValues.value = [...props.rolls]
    return
  }
  playDiceRollSound(props.rolls.length, props.outcome)
  rolling.value = true
  let ticks = 0
  timer = window.setInterval(() => {
    ticks += 1
    if (ticks >= 9) {
      if (timer) window.clearInterval(timer)
      timer = null
      displayValues.value = [...props.rolls]
      rolling.value = false
      return
    }
    displayValues.value = props.rolls.map(() => Math.floor(Math.random() * Math.max(2, props.sides)) + 1)
  }, 60)
}

watch(() => props.rolls, triggerRoll, { immediate: true, deep: true })
onBeforeUnmount(() => { if (timer) window.clearInterval(timer) })
</script>

<template>
  <div class="relative rounded-2xl border border-[var(--accent-border)]/50 bg-[var(--bg-canvas)]/70 p-4 flex flex-wrap items-center justify-center gap-3.5">
    <button
      type="button"
      class="absolute top-2 right-2 h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--accent-strong)] hover:bg-[var(--bg-hover)] cursor-pointer"
      @click="toggleMute"
    >
      <VolumeX v-if="muted" class="h-3.5 w-3.5" />
      <Volume2 v-else class="h-3.5 w-3.5" />
    </button>

    <div
      v-for="(val, idx) in displayValues"
      :key="idx"
      class="relative h-[74px] w-[74px] select-none transition-transform duration-150"
      :class="rolling ? 'scale-95 rotate-6' : 'scale-100'"
    >
      <svg viewBox="0 0 100 104" class="h-full w-full drop-shadow-[0_6px_14px_rgba(0,0,0,0.45)]">
        <polygon
          :points="geo.outline"
          :fill="outcome === 'critical' ? '#14532d' : outcome === 'fumble' ? '#7f1d1d' : 'var(--bg-surface-2)'"
          :stroke="outcome === 'critical' ? '#34d399' : outcome === 'fumble' ? '#f87171' : 'var(--accent-strong)'"
          stroke-width="2.5"
        />
        <polygon
          v-for="(f, fi) in geo.facets"
          :key="fi"
          :points="f.points"
          :fill="shadeFill(f.shade)"
        />
        <path :d="geo.ridges" fill="none" stroke="rgba(255,255,255,0.2)" stroke-width="1" />
      </svg>
      <span
        class="df-display absolute inset-x-0 text-center font-bold text-xl tabular-nums drop-shadow"
        :class="outcome === 'critical' ? 'text-emerald-300' : outcome === 'fumble' ? 'text-rose-300' : 'text-[var(--text-primary)]'"
        :style="{ top: `${geo.numberTop}px` }"
      >
        {{ val }}
      </span>
    </div>
  </div>
</template>
