import { ref } from 'vue'
import { forkTownTimeline } from '../api'
import type { TownCopy } from '../copy'
import { townSound } from '../sound'
import type { TownLiveEvent, TownSaveData } from '../types'

export interface ReplayDeps {
  activeTown: () => TownSaveData | null
  isRunning: { value: boolean }
  toggleSimulation: () => void
  playSpotlightEvent: (ev: TownLiveEvent) => void
  notify: (msg: string) => void
  copy: () => TownCopy
  refreshLobbyData: () => Promise<void>
}

export function createReplay(deps: ReplayDeps) {
  const replayMode = ref(false)
  const replayIndex = ref(0)

  function enterReplayMode() {
    const hist = deps.activeTown()?.timelineHistory ?? []
    if (hist.length === 0) {
      deps.notify(deps.copy().v2.replayEmpty)
      return
    }
    if (deps.isRunning.value) deps.toggleSimulation()
    replayMode.value = true
    replayIndex.value = hist.length - 1
    scrubReplay(replayIndex.value)
  }

  function exitReplayMode() {
    replayMode.value = false
  }

  function scrubReplay(idx: number) {
    const hist = deps.activeTown()?.timelineHistory ?? []
    if (hist.length === 0) return
    const clamped = Math.max(0, Math.min(hist.length - 1, idx))
    replayIndex.value = clamped
    const frame = hist[clamped]
    if (frame?.event) {
      deps.playSpotlightEvent(frame.event)
    }
  }

  async function forkCurrentTimeline(newName = ''): Promise<string | null> {
    const town = deps.activeTown()
    if (!town) return null
    try {
      const res = await forkTownTimeline(town.id, newName)
      if (res.ok && res.town) {
        await deps.refreshLobbyData()
        townSound.sealContract()
        deps.notify(deps.copy().v2.forkedToast(res.town.name))
        return res.town.id
      }
    } catch {
      // Ignore offline
    }
    return null
  }

  return {
    replayMode,
    replayIndex,
    enterReplayMode,
    exitReplayMode,
    scrubReplay,
    forkCurrentTimeline,
  }
}
