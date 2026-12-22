<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { ContextualGuideStep } from './guideTypes'

interface TargetRect {
  left: number
  top: number
  right: number
  bottom: number
  width: number
  height: number
}

const props = withDefaults(defineProps<{
  guideId: string
  steps: ContextualGuideStep[]
  autoStart?: boolean
}>(), {
  autoStart: false,
})

const emit = defineEmits<{
  started: [guideId: string]
  finished: [guideId: string]
  skipped: [guideId: string]
}>()

const { t } = useAppLocale()
const STORAGE_PREFIX = 'diceframe:guide:'
const active = ref(false)
const index = ref(0)
const targetRect = ref<TargetRect | null>(null)
const viewport = ref({ width: 1280, height: 800 })
let listenersBound = false
const timers = new Set<number>()

const currentStep = computed<ContextualGuideStep | null>(() => props.steps[index.value] || null)
const isLast = computed(() => index.value >= props.steps.length - 1)
const storageKey = computed(() => `${STORAGE_PREFIX}${props.guideId}`)

const spotlightStyle = computed(() => {
  const rect = targetRect.value
  if (!rect) return null
  return {
    left: `${Math.max(0, rect.left - 6)}px`,
    top: `${Math.max(0, rect.top - 6)}px`,
    width: `${Math.max(0, rect.width + 12)}px`,
    height: `${Math.max(0, rect.height + 12)}px`,
  }
})

const cardStyle = computed(() => {
  const width = Math.min(360, Math.max(280, viewport.value.width - 32))
  const pad = 16
  const gap = 16
  const rect = targetRect.value
  if (!rect) {
    return {
      width: `${width}px`,
      left: `${Math.max(pad, (viewport.value.width - width) / 2)}px`,
      top: `${Math.max(pad, (viewport.value.height - 220) / 2)}px`,
    }
  }
  const placement = currentStep.value?.placement || (rect.bottom + 230 > viewport.value.height ? 'top' : 'bottom')
  let top = placement === 'top' ? rect.top - gap - 190 : rect.bottom + gap
  if (placement === 'left' || placement === 'right') {
    top = rect.top + rect.height / 2 - 90
  }
  let left = rect.left + rect.width / 2 - width / 2
  if (placement === 'left') left = rect.left - gap - width
  if (placement === 'right') left = rect.right + gap
  left = Math.max(pad, Math.min(left, viewport.value.width - width - pad))
  top = Math.max(pad, Math.min(top, viewport.value.height - 210))
  return { width: `${width}px`, left: `${left}px`, top: `${top}px` }
})

function clearTimers() {
  for (const id of timers) window.clearTimeout(id)
  timers.clear()
}

function measure() {
  if (typeof window === 'undefined') return
  viewport.value = { width: window.innerWidth || 1280, height: window.innerHeight || 800 }
  const step = currentStep.value
  if (!step?.target || typeof document === 'undefined') {
    targetRect.value = null
    return
  }
  const el = document.querySelector(step.target) as HTMLElement | null
  if (!el) {
    targetRect.value = null
    return
  }
  const rect = el.getBoundingClientRect()
  targetRect.value = {
    left: rect.left,
    top: rect.top,
    right: rect.right,
    bottom: rect.bottom,
    width: rect.width,
    height: rect.height,
  }
}

function scheduleMeasure() {
  clearTimers()
  measure()
  const id = window.setTimeout(() => {
    timers.delete(id)
    measure()
  }, 260)
  timers.add(id)
}

function focusCurrentTarget() {
  const selector = currentStep.value?.target
  if (!selector || typeof document === 'undefined') {
    measure()
    return
  }
  const el = document.querySelector(selector) as HTMLElement | null
  if (!el) {
    measure()
    return
  }
  el.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
  scheduleMeasure()
}

function bindListeners() {
  if (listenersBound || typeof window === 'undefined') return
  listenersBound = true
  window.addEventListener('resize', measure)
  window.addEventListener('scroll', measure, true)
}

function unbindListeners() {
  if (!listenersBound || typeof window === 'undefined') return
  listenersBound = false
  window.removeEventListener('resize', measure)
  window.removeEventListener('scroll', measure, true)
}

function markSeen() {
  try { localStorage.setItem(storageKey.value, 'done') } catch { /* ignore */ }
}

function start() {
  if (!props.steps.length) return
  index.value = 0
  active.value = true
  bindListeners()
  emit('started', props.guideId)
  void nextTick(focusCurrentTarget)
}

function stop(mark = false) {
  if (!active.value) return
  active.value = false
  unbindListeners()
  clearTimers()
  targetRect.value = null
  if (mark) markSeen()
}

function next() {
  if (isLast.value) {
    stop(true)
    emit('finished', props.guideId)
    return
  }
  index.value += 1
  void nextTick(focusCurrentTarget)
}

function prev() {
  if (index.value <= 0) return
  index.value -= 1
  void nextTick(focusCurrentTarget)
}

function skip() {
  stop(true)
  emit('skipped', props.guideId)
}

watch(() => [active.value, index.value] as const, () => {
  if (active.value) scheduleMeasure()
})

onMounted(() => {
  if (!props.autoStart) return
  try {
    if (!localStorage.getItem(storageKey.value)) start()
  } catch {
    start()
  }
})

onBeforeUnmount(() => {
  unbindListeners()
  clearTimers()
})

defineExpose({ start, stop, next, prev })
</script>

<template>
  <div v-if="active && currentStep" class="fixed inset-0 z-[80]" data-testid="contextual-guide">
    <div
      v-if="spotlightStyle"
      class="pointer-events-none fixed z-[80] rounded-xl border-2 border-[var(--accent-strong)] shadow-[0_0_0_9999px_rgba(3,6,12,0.68)] transition-all duration-200"
      :style="spotlightStyle"
    />
    <div v-else class="fixed inset-0 z-[80] bg-[rgb(3_6_12_/_0.68)]" />

    <section
      class="fixed z-[81] rounded-2xl border border-[var(--accent-border)] bg-[var(--bg-surface-1)] p-4 shadow-2xl space-y-3 text-xs"
      :style="cardStyle"
      role="dialog"
      aria-modal="true"
      :aria-label="t(currentStep.titleKey)"
      tabindex="-1"
      @keydown.esc.stop="skip"
    >
      <div class="flex items-start justify-between gap-3">
        <div class="space-y-1 min-w-0">
          <span class="block text-[10.5px] font-mono text-[var(--accent-strong)]">{{ index + 1 }} / {{ steps.length }}</span>
          <h3 class="df-display text-[15px] font-bold text-[var(--text-primary)]">{{ t(currentStep.titleKey) }}</h3>
        </div>
        <button
          type="button"
          class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer shrink-0"
          :aria-label="t('guideSkip')"
          @click="skip"
        >
          <X class="h-3.5 w-3.5" />
        </button>
      </div>
      <p class="text-[12px] leading-relaxed text-[var(--text-secondary)]">{{ t(currentStep.bodyKey) }}</p>
      <div class="flex items-center justify-between gap-2 pt-1">
        <DfButton size="xs" variant="ghost" @click="skip">{{ t('guideSkip') }}</DfButton>
        <div class="flex items-center gap-1.5">
          <DfButton v-if="index > 0" size="xs" variant="outline" @click="prev">
            <ChevronLeft class="h-3.5 w-3.5" />
            <span>{{ t('previous') }}</span>
          </DfButton>
          <DfButton size="xs" variant="primary" data-testid="contextual-guide-next" @click="next">
            <span>{{ isLast ? t('guideDone') : t('next') }}</span>
            <ChevronRight v-if="!isLast" class="h-3.5 w-3.5" />
          </DfButton>
        </div>
      </div>
    </section>
  </div>
</template>
