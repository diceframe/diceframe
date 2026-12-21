<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { Volume2, VolumeX } from 'lucide-vue-next'
import type { CheckResult } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { projectedFaces, validPercentileDice, type ProjectedDieFace } from './presentation'
import { polyGeometryForSides } from './polyhedron'
import { isDiceSoundMuted, playDiceRollSound, setDiceSoundMuted, type DiceSoundOutcome } from './sound'
import './diceTray.css'

type DieTone = 'normal' | 'critical' | 'fumble'

const props = defineProps<{
  check: CheckResult
  revealed: boolean
  rolling?: boolean
  animateReveal?: boolean
  customFaces?: ProjectedDieFace[]
}>()

const { t } = useAppLocale()
const materialId = useId()
const muted = ref(isDiceSoundMuted())

const percentile = computed(() => !props.customFaces?.length && props.revealed && validPercentileDice(props.check.percentile_dice))
const faces = computed<ProjectedDieFace[]>(() => {
  if (!props.revealed) return []
  if (props.customFaces?.length) return props.customFaces
  return projectedFaces(props.check)
})
const fallback = computed(() =>
  (props.check.rolls?.length ? props.check.rolls : [props.check.roll])
    .filter(value => typeof value === 'number')
    .join(', '),
)

const sealedSides = computed(() => {
  const match = String(props.check.dice || '').match(/d(4|6|8|10|12|20|100)\b/i)
  return match ? Number(match[1]) : 20
})
const sealedGeometry = computed(() => polyGeometryForSides(sealedSides.value))

function dieTone(face: { value: number; sides: number; taken: boolean }, index: number): DieTone {
  const adopted = face.taken && !(percentile.value && index === 0)
  if (!adopted && faces.value.length > 1) return 'normal'
  if (props.check.is_critical) return 'critical'
  if (props.check.is_fumble) return 'fumble'
  if (face.sides === 20 && face.value === 20) return 'critical'
  if (face.sides === 20 && face.value === 1) return 'fumble'
  return 'normal'
}

const trayOutcome = computed<DiceSoundOutcome>(() => {
  if (!props.revealed) return 'normal'
  if (props.check.is_critical) return 'critical'
  if (props.check.is_fumble) return 'fumble'
  for (let i = 0; i < faces.value.length; i++) {
    const tone = dieTone(faces.value[i]!, i)
    if (tone !== 'normal') return tone
  }
  return 'normal'
})

const scrambleLabels = ref<string[] | null>(null)
let scrambleRaf = 0

function stopScramble() {
  if (scrambleRaf) {
    cancelAnimationFrame(scrambleRaf)
    scrambleRaf = 0
  }
  scrambleLabels.value = null
}

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function randomFaceLabel(sides: number, isPercentileTens: boolean, isPercentileUnits: boolean): string {
  if (isPercentileUnits) return String(Math.floor(Math.random() * 10))
  if (isPercentileTens) return String(Math.floor(Math.random() * 10) * 10).padStart(2, '0')
  return String(Math.floor(Math.random() * Math.max(2, sides)) + 1)
}

function triggerRevealEffects() {
  stopScramble()
  if (!props.revealed || !props.animateReveal || !faces.value.length) return
  playDiceRollSound(faces.value.length, trayOutcome.value)
  if (prefersReducedMotion() || typeof requestAnimationFrame !== 'function') return

  const targetFaces = faces.value.slice(0, 12)
  const isPct = percentile.value
  const duration = 360
  let startTime = 0
  let lastTick = 0

  const step = (now: number) => {
    if (!startTime) startTime = now
    const elapsed = now - startTime
    if (elapsed >= duration) {
      stopScramble()
      return
    }
    if (!lastTick || now - lastTick >= 46) {
      lastTick = now
      scrambleLabels.value = targetFaces.map((face, idx) => {
        const settleAt = 210 + idx * 32
        if (elapsed >= settleAt) return face.label
        return randomFaceLabel(face.sides, isPct && idx > 0, isPct && idx === 0)
      })
    }
    scrambleRaf = requestAnimationFrame(step)
  }
  scrambleRaf = requestAnimationFrame(step)
}

function toggleMute() {
  muted.value = !muted.value
  setDiceSoundMuted(muted.value)
}

function displayLabel(face: { label: string }, index: number): string {
  return scrambleLabels.value?.[index] ?? face.label
}

function dieLabel(face: { value: number; sides: number; taken: boolean }, index: number): string {
  const identity = percentile.value ? (index === 0 ? t('diceUnitsDie') : t('diceTensDie')) : `d${face.sides}`
  const adopted = face.taken && !(percentile.value && index === 0)
  return `${identity} ${face.value}${adopted ? ` ${t('checkDiceTaken')}` : ''}`
}

onMounted(() => {
  if (props.revealed && props.animateReveal) triggerRevealEffects()
})

watch(
  () => [props.revealed, props.animateReveal, props.check.roll, props.customFaces] as const,
  ([revealed, animate]) => {
    if (revealed && animate) triggerRevealEffects()
    else stopScramble()
  },
)

onBeforeUnmount(stopScramble)
</script>

<template>
  <div
    class="df-dice-tray"
    :class="{
      'df-dice-tray-rolling': rolling,
      'df-dice-tray-sealed': !revealed,
      'df-dice-tray-reveal': animateReveal && revealed,
      'df-dice-tray-has-taken': faces.some(face => face.taken),
      'df-dice-tray-critical': trayOutcome === 'critical',
      'df-dice-tray-fumble': trayOutcome === 'fumble',
    }"
    data-testid="dice-tray"
  >
    <div class="df-dice-tray-felt" aria-hidden="true" />
    <div class="df-dice-tray-rim" aria-hidden="true" />

    <button
      v-if="revealed"
      type="button"
      class="df-dice-sound-toggle"
      data-testid="dice-sound-toggle"
      :aria-pressed="!muted"
      :title="muted ? t('diceSoundUnmute') : t('diceSoundMute')"
      :aria-label="muted ? t('diceSoundUnmute') : t('diceSoundMute')"
      @click="toggleMute"
    >
      <VolumeX v-if="muted" class="h-3.5 w-3.5" />
      <Volume2 v-else class="h-3.5 w-3.5" />
    </button>

    <template v-if="revealed && faces.length">
      <div
        v-for="(face, index) in faces.slice(0, 12)"
        :key="index"
        class="df-tray-die"
        :class="[
          { 'df-tray-die-taken': face.taken, 'df-tray-die-cube': face.sides === 6, 'df-tray-die-d4': face.sides === 4 },
          `df-tray-die--${dieTone(face, index)}`,
        ]"
        :style="{ '--die-delay': `${index * 85}ms` }"
        role="group"
        :aria-label="dieLabel(face, index)"
        :data-die-value="face.value"
        :data-taken="String(face.taken)"
        :data-tone="dieTone(face, index)"
      >
        <span class="df-tray-die-shadow" aria-hidden="true" />
        <span class="df-tray-die-impact" aria-hidden="true" />
        <span v-if="dieTone(face, index) !== 'normal'" class="df-tray-die-aura" aria-hidden="true" />
        <div class="df-tray-die-body">
          <svg viewBox="0 0 100 104" aria-hidden="true" focusable="false">
            <defs>
              <linearGradient :id="`${materialId}-sheen-${index}`" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stop-color="white" stop-opacity="0.34" />
                <stop offset="45%" stop-color="white" stop-opacity="0.06" />
                <stop offset="100%" stop-color="black" stop-opacity="0.18" />
              </linearGradient>
            </defs>
            <g>
              <polygon
                v-for="(facet, fIdx) in polyGeometryForSides(face.sides).facets"
                :key="fIdx"
                :points="facet.points"
                :class="`df-die-facet df-die-facet--${facet.shade}`"
              />
              <polygon
                :points="polyGeometryForSides(face.sides).outline"
                :fill="`url(#${materialId}-sheen-${index})`"
                class="df-die-sheen"
              />
              <path :d="polyGeometryForSides(face.sides).ridges" class="df-die-ridges" />
              <polygon :points="polyGeometryForSides(face.sides).outline" class="df-die-outline" />
            </g>
          </svg>
          <b
            class="df-tray-die-number"
            :style="{ top: `${polyGeometryForSides(face.sides).numberTop}px` }"
          >{{ displayLabel(face, index) }}</b>
        </div>
        <small>{{ percentile ? (index === 0 ? t('diceUnitsDie') : t('diceTensDie')) : `d${face.sides}` }}</small>
        <span class="df-tray-die-caption">{{ face.taken && !(percentile && index === 0) ? t('checkDiceTaken') : '\u00a0' }}</span>
      </div>
      <span v-if="faces.length > 12" class="df-tray-extra">+{{ faces.length - 12 }}</span>
    </template>

    <p v-else-if="revealed" class="df-dice-tray-fallback">{{ check.dice }} · {{ t('checkDiceFaces', { rolls: fallback }) }}</p>

    <div v-else class="df-tray-seal" aria-hidden="true">
      <div class="df-tray-seal-die">
        <svg viewBox="0 0 100 104" focusable="false">
          <polygon
            v-for="(facet, fIdx) in sealedGeometry.facets"
            :key="fIdx"
            :points="facet.points"
            :class="`df-die-facet df-die-facet--${facet.shade}`"
          />
          <path :d="sealedGeometry.ridges" class="df-die-ridges" />
          <polygon :points="sealedGeometry.outline" class="df-die-outline" />
        </svg>
        <span class="df-tray-seal-glyph">?</span>
      </div>
      <small>{{ check.dice }}</small>
    </div>
  </div>
</template>
