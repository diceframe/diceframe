import { ref } from 'vue'
import type { AppLocale } from '@/lib/i18n'
import { stepTownTick } from '../api'
import type { TownCopy } from '../copy'
import { townSound } from '../sound'
import type { TownLiveEvent, TownSaveData } from '../types'

export interface SimulationDeps {
  activeTown: () => TownSaveData | null
  locale: { value: AppLocale }
  activeShareCode: { value: string }
  applyServerState: (next: TownSaveData | null | undefined) => void
  notify: (msg: string) => void
  copy: () => TownCopy
}

export function createSimulation(deps: SimulationDeps) {
  const timeSpeed = ref<0 | 0.5 | 1 | 2>(1)
  const isRunning = ref(true)
  const tickInFlight = ref(false)
  const activeStageTurn = ref<{
    eventId: string
    speakerId: string
    speakerName: string
    roleTitle: string
    listenerId?: string
    listenerName?: string
    action?: string
    locationId: string
    speech: string
    innerThought: string
    timeText: string
    day: number
  } | null>(null)
  const activeBubbleMap = ref<Record<string, { speech: string; innerThought: string; isPrimary: boolean; expiresAt: number }>>({})
  let simLoopTimer: number | null = null
  const bubbleTimers: number[] = []

  function clearBubbleTimers() {
    while (bubbleTimers.length > 0) {
      const id = bubbleTimers.pop()
      if (id !== undefined) window.clearTimeout(id)
    }
  }

  function stopSimulationLoop() {
    if (simLoopTimer !== null) {
      window.clearTimeout(simLoopTimer)
      simLoopTimer = null
    }
    clearBubbleTimers()
  }

  function playSpotlightEvent(ev: TownLiveEvent) {
    clearBubbleTimers()
    const turns = ev.turns ?? []
    if (turns.length === 0) return

    const showTurn = (idx: number) => {
      const t = turns[idx] as typeof turns[number] & { listenerId?: string; listenerName?: string; action?: string }
      if (!t) return
      const fallbackPartnerId = t.speakerId === ev.speakerAId ? ev.speakerBId : ev.speakerAId
      const resolvedListenerId = t.listenerId || fallbackPartnerId || ''
      const resolvedListenerName =
        t.listenerName || deps.activeTown()?.npcs.find((n) => n.id === resolvedListenerId)?.name || ''
      activeStageTurn.value = {
        eventId: ev.id,
        speakerId: t.speakerId,
        speakerName: t.speakerName,
        roleTitle: t.roleTitle || '',
        listenerId: resolvedListenerId,
        listenerName: resolvedListenerName,
        action: t.action || '',
        locationId: ev.locationId,
        speech: t.speech,
        innerThought: t.innerThought || '',
        timeText: ev.timeText,
        day: ev.day,
      }
      // Keep ONLY ONE active primary bark in world-space; listener gets compact reaction indicator (zero overlap!)
      const nextMap: Record<string, { speech: string; innerThought: string; isPrimary: boolean; expiresAt: number }> = {
        [t.speakerId]: {
          speech: t.speech,
          innerThought: t.innerThought || '',
          isPrimary: true,
          expiresAt: Date.now() + 8500,
        },
      }
      if (resolvedListenerId && resolvedListenerId !== t.speakerId) {
        nextMap[resolvedListenerId] = {
          speech: '',
          innerThought: '',
          isPrimary: false,
          expiresAt: Date.now() + 8500,
        }
      }
      activeBubbleMap.value = nextMap
    }

    // Clear stale bubbles from previous cast, show Turn 1 immediately, then step cleanly through every turn
    const turnIntervalMs = timeSpeed.value === 2 ? 2000 : timeSpeed.value === 0.5 ? 6400 : 3200
    activeBubbleMap.value = {}
    showTurn(0)
    for (let ti = 1; ti < turns.length; ti++) {
      bubbleTimers.push(window.setTimeout(() => showTurn(ti), turnIntervalMs * ti))
    }
  }

  function currentTickDelayMs(): number {
    if (timeSpeed.value === 2) return 4600
    if (timeSpeed.value === 0.5) return 18400
    return 9200
  }

  function scheduleNextTick(delayMs?: number) {
    if (simLoopTimer !== null) window.clearTimeout(simLoopTimer)
    if (!isRunning.value || !deps.activeTown()) return
    const waitMs = delayMs ?? currentTickDelayMs()
    simLoopTimer = window.setTimeout(() => {
      void triggerTickNow()
    }, waitMs)
  }

  function setSimulationSpeed(speed: 0.5 | 1 | 2) {
    timeSpeed.value = speed
    if (!isRunning.value) {
      isRunning.value = true
    }
    if (!tickInFlight.value) {
      scheduleNextTick(currentTickDelayMs())
    }
  }

  async function triggerTickNow() {
    const town = deps.activeTown()
    if (!town || tickInFlight.value) return
    tickInFlight.value = true
    try {
      const res = await stepTownTick(town.id, deps.locale.value, deps.activeShareCode.value)
      if (res.state) {
        deps.applyServerState(res.state)
      }
      if (res.ok && res.event) {
        playSpotlightEvent(res.event)
        if (res.event.clueTitle) {
          deps.notify(deps.copy().v2.clueUnlockedToast(res.event.clueTitle))
        } else if (res.event.scenarioBeat) {
          const beatTxt = deps.copy().v4.formatScenarioBeat(res.event.scenarioBeat)
          if (beatTxt) deps.notify(beatTxt)
        }
      }
    } catch {
      // Offline or transient failure: pause gently without crashing UI
    } finally {
      tickInFlight.value = false
      if (isRunning.value) scheduleNextTick()
    }
  }

  function startSimulationLoop(initialDelayMs = 1400) {
    isRunning.value = true
    scheduleNextTick(initialDelayMs)
  }

  function toggleSimulation() {
    isRunning.value = !isRunning.value
    if (isRunning.value) {
      townSound.click()
      scheduleNextTick(1000)
    } else {
      if (simLoopTimer !== null) {
        window.clearTimeout(simLoopTimer)
        simLoopTimer = null
      }
    }
  }

  return {
    timeSpeed,
    isRunning,
    tickInFlight,
    activeStageTurn,
    activeBubbleMap,
    playSpotlightEvent,
    stopSimulationLoop,
    startSimulationLoop,
    toggleSimulation,
    setSimulationSpeed,
    triggerTickNow,
  }
}
