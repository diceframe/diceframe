import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  hasCompletedTour,
  markTourCompleted,
  waitForUiPreferencesSync,
} from '@/composables/useUiPreferences'
import type { ContextualGuideStep } from './guideTypes'

interface TargetRect {
  left: number
  top: number
  right: number
  bottom: number
  width: number
  height: number
}

export interface GuideRegisterOptions {
  autoStart?: boolean
  delayMs?: number
}

type GuideStepsSource = ContextualGuideStep[] | (() => ContextualGuideStep[])

interface GuideRegistration {
  steps: GuideStepsSource
}

const STORAGE_PREFIX = 'diceframe:guide:'
const guides = new Map<string, GuideRegistration>()
const revision = ref(0)
const currentGuideId = ref('')
const activeGuideId = ref('')
const stepIndex = ref(0)
const targetRect = ref<TargetRect | null>(null)
const viewport = ref({ width: 1280, height: 800 })
const autoTimers = new Map<string, number>()
let listenersBound = false
const timers = new Set<number>()

function resolveSteps(id: string): ContextualGuideStep[] {
  const entry = guides.get(id)
  if (!entry) return []
  return typeof entry.steps === 'function' ? entry.steps() : entry.steps
}

const activeSteps = computed<ContextualGuideStep[]>(() => {
  void revision.value
  return activeGuideId.value ? resolveSteps(activeGuideId.value) : []
})
const active = computed(() => Boolean(activeGuideId.value && activeSteps.value.length))
const currentStep = computed<ContextualGuideStep | null>(() => activeSteps.value[stepIndex.value] || null)
const isLast = computed(() => stepIndex.value >= activeSteps.value.length - 1)
const hasCurrentGuide = computed(() => {
  void revision.value
  return Boolean(currentGuideId.value && resolveSteps(currentGuideId.value).length)
})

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
  if (placement === 'left' || placement === 'right') top = rect.top + rect.height / 2 - 90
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

function clearAutoTimer(id: string) {
  const timer = autoTimers.get(id)
  if (timer !== undefined) {
    window.clearTimeout(timer)
    autoTimers.delete(id)
  }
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

function hasLocalSeenGuide(id: string): boolean {
  try { return localStorage.getItem(`${STORAGE_PREFIX}${id}`) === 'done' } catch { return false }
}

function hasSeenGuide(id: string): boolean {
  return hasCompletedTour(id) || hasLocalSeenGuide(id)
}

function markSeen(id: string) {
  try { localStorage.setItem(`${STORAGE_PREFIX}${id}`, 'done') } catch { /* ignore */ }
  markTourCompleted(id)
}

function migrateLocalSeenGuide(id: string) {
  if (hasCompletedTour(id) || !hasLocalSeenGuide(id)) return
  // 页面挂载早于 AppShell 发起偏好同步，延后一拍再等待同步结束，避免覆盖服务端列表。
  void Promise.resolve()
    .then(() => waitForUiPreferencesSync())
    .then(() => {
      if (hasSeenGuide(id)) markTourCompleted(id)
    })
}

function startGuide(id?: string): boolean {
  const target = id || currentGuideId.value
  if (!target) return false
  revision.value += 1
  if (!resolveSteps(target).length) return false
  clearAutoTimer(target)
  activeGuideId.value = target
  stepIndex.value = 0
  bindListeners()
  void nextTick(focusCurrentTarget)
  return true
}

function scheduleAutoStart(id: string, delayMs: number) {
  clearAutoTimer(id)
  if (typeof window === 'undefined') return
  const timer = window.setTimeout(() => {
    autoTimers.delete(id)
    void waitForUiPreferencesSync().then(() => {
      if (!guides.has(id) || active.value || hasSeenGuide(id)) return
      startGuide(id)
    })
  }, Math.max(0, delayMs))
  autoTimers.set(id, timer)
}

function registerGuide(
  id: string,
  steps: GuideStepsSource,
  options: GuideRegisterOptions = {},
): () => void {
  const entry: GuideRegistration = { steps }
  guides.set(id, entry)
  currentGuideId.value = id
  revision.value += 1
  if (options.autoStart !== false) {
    if (!hasSeenGuide(id)) {
      scheduleAutoStart(id, options.delayMs ?? 650)
    } else {
      migrateLocalSeenGuide(id)
    }
  }
  return () => {
    clearAutoTimer(id)
    if (guides.get(id) !== entry) return
    guides.delete(id)
    if (currentGuideId.value === id) {
      const remaining = [...guides.keys()]
      currentGuideId.value = remaining.at(-1) || ''
    }
    if (activeGuideId.value === id) stopGuide()
    revision.value += 1
  }
}

function stopGuide(mark = false) {
  if (mark && activeGuideId.value) markSeen(activeGuideId.value)
  activeGuideId.value = ''
  stepIndex.value = 0
  unbindListeners()
  clearTimers()
  targetRect.value = null
}

function next() {
  if (!active.value) return
  if (isLast.value) {
    stopGuide(true)
    return
  }
  stepIndex.value += 1
  void nextTick(focusCurrentTarget)
}

function prev() {
  if (!active.value || stepIndex.value <= 0) return
  stepIndex.value -= 1
  void nextTick(focusCurrentTarget)
}

function skip() {
  stopGuide(true)
}

function resetGuideState() {
  for (const id of [...autoTimers.keys()]) clearAutoTimer(id)
  guides.clear()
  currentGuideId.value = ''
  activeGuideId.value = ''
  stepIndex.value = 0
  targetRect.value = null
  unbindListeners()
  clearTimers()
  revision.value += 1
}

const tourState = {
  active,
  activeGuideId,
  activeSteps,
  currentStep,
  stepIndex,
  isLast,
  hasCurrentGuide,
  targetRect,
  spotlightStyle,
  cardStyle,
}

export function useGuidedTour() {
  return {
    ...tourState,
    currentGuideId,
    hasSeen: hasSeenGuide,
    register: registerGuide,
    start: startGuide,
    startCurrent: () => startGuide(currentGuideId.value),
    stop: stopGuide,
    next,
    prev,
    skip,
  }
}

export function usePageGuide(
  id: string,
  steps: GuideStepsSource,
  options: GuideRegisterOptions = {},
) {
  const tour = useGuidedTour()
  let unregister: (() => void) | null = null
  onMounted(() => {
    unregister = tour.register(id, steps, options)
  })
  onBeforeUnmount(() => {
    unregister?.()
    unregister = null
  })
  return {
    start: () => tour.start(id),
  }
}

export function registerPageGuide(id: string, steps: GuideStepsSource, options: GuideRegisterOptions = {}): () => void {
  return registerGuide(id, steps, options)
}

export function startPageGuide(id?: string): boolean {
  return startGuide(id)
}

export function resetGuidedTourForTest() {
  resetGuideState()
}
