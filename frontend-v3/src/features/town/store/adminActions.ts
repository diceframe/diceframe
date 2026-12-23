import { ApiError } from '@/api/client'
import {
  clearPlotImageOnServer,
  generateTownArtOnServer,
  importDfCharacterToTown,
  inviteVisitorOnServer,
  performSkillCheckOnServer,
  postBulletinOnServer,
  resolveCaseOnServer,
  saveCustomLoreOnServer,
  saveZoneMapOnServer,
  setScenarioKindOnServer,
  setStorytellerOnServer,
  switchZoneOnServer,
  updateTownLorebooks,
  upgradeBuildingPlotOnServer,
  uploadPlotImageOnServer,
} from '../api'
import type { TownCopy } from '../copy'
import { townSound } from '../sound'
import type {
  TownCustomLoreEntry,
  TownPropKind,
  TownSaveData,
  TownScenarioKind,
  TownSkillName,
  TownStoryteller,
} from '../types'

export interface AdminActionsDeps {
  activeTown: () => TownSaveData | null
  activeShareCode: { value: string }
  copy: () => TownCopy
  notify: (msg: string) => void
  applyServerState: (next: TownSaveData | null | undefined) => void
  persist: () => void
  dispatchCommand: (command: Record<string, unknown>, tx?: number, ty?: number) => Promise<boolean>
  sceneVersion: { value: number }
  endingModalOpen: { value: boolean }
  diceCheckOpen: { value: boolean }
}

export function createAdminActions(deps: AdminActionsDeps) {
  async function toggleLorebookBinding(worldId: string) {
    const town = deps.activeTown()
    if (!town) return
    const cur = new Set(town.lorebookWorldIds ?? [])
    if (cur.has(worldId)) cur.delete(worldId)
    else cur.add(worldId)
    const nextIds = [...cur]
    try {
      const updated = await updateTownLorebooks(town.id, nextIds)
      deps.applyServerState(updated)
      deps.notify(deps.copy().dfLorebooksSaved)
    } catch {
      town.lorebookWorldIds = nextIds
      deps.persist()
    }
  }

  async function inviteDfCharacter(
    cardId: string,
    options?: { spriteSheetUrl?: string; customPortraitUrl?: string },
  ) {
    const town = deps.activeTown()
    if (!town) return false
    try {
      const res = await importDfCharacterToTown(town.id, cardId, options)
      if (res.state) deps.applyServerState(res.state)
      if (res.ok && res.npc) {
        townSound.sealContract()
        deps.notify(deps.copy().dfImportCharacterDone(res.npc.name))
        return true
      }
    } catch {
      // Ignore if already imported
    }
    return false
  }

  async function runSkillCheck(payload: {
    targetType: 'npc' | 'object' | 'scene'
    targetId: string
    skill: TownSkillName
    approach?: string
  }) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await performSkillCheckOnServer(town.id, payload, deps.activeShareCode.value)
    if (res.state) deps.applyServerState(res.state)
    if (res.ending) deps.endingModalOpen.value = true
    return res
  }

  async function submitAccusation(accusedNpcId: string, motiveNote = '') {
    const town = deps.activeTown()
    if (!town) return null
    const res = await resolveCaseOnServer(
      town.id,
      { accusedNpcId, motiveNote },
      deps.activeShareCode.value,
    )
    if (res.state) deps.applyServerState(res.state)
    if (res.ok && res.ending) {
      deps.diceCheckOpen.value = false
      deps.endingModalOpen.value = true
      townSound.sealContract()
    }
    return res
  }

  async function saveTownCustomLore(entries: TownCustomLoreEntry[]) {
    const town = deps.activeTown()
    if (!town) return false
    const res = await saveCustomLoreOnServer(town.id, entries)
    if (res.state) deps.applyServerState(res.state)
    return Boolean(res.ok)
  }

  async function upgradeBuildingPlot(plotId: string) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await upgradeBuildingPlotOnServer(town.id, plotId)
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      townSound.sealContract()
      deps.sceneVersion.value += 1
    } else if (res.code === 'not_enough_gold') {
      deps.notify(deps.copy().toasts.notEnoughGold)
    } else if (res.code === 'not_enough_wood') {
      deps.notify(deps.copy().toasts.notEnoughItems)
    }
    return res
  }

  async function replacePlotImage(plotId: string, file: Blob) {
    const town = deps.activeTown()
    if (!town) return null
    try {
      const res = await uploadPlotImageOnServer(town.id, plotId, file)
      if (res.state) deps.applyServerState(res.state)
      if (res.ok) {
        townSound.sealContract()
        deps.sceneVersion.value += 1
        deps.notify(deps.copy().v4.plotImageUpdatedToast)
      } else {
        deps.notify(deps.copy().v4.uploadFailedToast)
      }
      return res
    } catch {
      deps.notify(deps.copy().v4.uploadFailedToast)
      return null
    }
  }

  async function clearPlotImage(plotId: string) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await clearPlotImageOnServer(town.id, plotId)
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      townSound.click()
      deps.sceneVersion.value += 1
      deps.notify(deps.copy().v4.plotImageClearedToast)
    }
    return res
  }

  async function generateTownArt(payload: {
    kind: 'portrait' | 'sprite21' | 'prop' | 'building' | 'map'
    prompt?: string
    styleHint?: string
    propKind?: TownPropKind
    extraInstructions?: string
  }) {
    deps.notify(deps.copy().v4.artGenWorkingToast)
    try {
      const res = await generateTownArtOnServer(payload)
      if (!res.ok) {
        if (
          res.code === 'imagegen_not_configured'
          || res.code === 'imagegen_provider_missing'
          || res.code === 'imagegen_disabled'
        ) {
          deps.notify(deps.copy().v4.artGenNeedConfigToast)
        } else {
          deps.notify(res.detail || deps.copy().v4.artGenFailedToast)
        }
      } else {
        townSound.sealContract()
        deps.notify(deps.copy().v4.artGenSuccessToast)
      }
      return res
    } catch (err) {
      const code = err instanceof ApiError ? err.code : undefined
      if (
        code === 'imagegen_not_configured'
        || code === 'imagegen_provider_missing'
        || code === 'imagegen_disabled'
      ) {
        deps.notify(deps.copy().v4.artGenNeedConfigToast)
      } else {
        deps.notify(err instanceof Error ? err.message : deps.copy().v4.artGenFailedToast)
      }
      return { ok: false, code }
    }
  }

  async function saveCustomZoneMap(payload: {
    zoneId: string
    zoneName: string
    kind: 'overworld' | 'interior'
    imageBase64?: string
    tmj: Record<string, unknown>
    worldWidth: number
    worldHeight: number
  }) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await saveZoneMapOnServer(town.id, payload)
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      deps.sceneVersion.value += 1
      deps.notify(deps.copy().v4.forgeMapSavedToast)
    }
    return res
  }

  async function switchTownZone(zoneId: string) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await switchZoneOnServer(town.id, zoneId, deps.activeShareCode.value)
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      deps.sceneVersion.value += 1
    }
    return res
  }

  async function inviteTownVisitor(payload: { name: string; originTown?: string; note?: string }) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await inviteVisitorOnServer(town.id, payload, deps.activeShareCode.value)
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) townSound.sealContract()
    return res
  }

  async function postTownBulletin(payload: { title: string; content: string; isAnonymous?: boolean; isRumor?: boolean }) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await postBulletinOnServer(town.id, payload, deps.activeShareCode.value)
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      townSound.sealContract()
      deps.notify(deps.copy().v4.bulletinPostedToast)
    }
    return res
  }

  async function changeStoryteller(storyteller: TownStoryteller) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await setStorytellerOnServer(town.id, storyteller)
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) townSound.click()
    return res
  }

  async function changeScenarioKind(scenarioKind: TownScenarioKind) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await setScenarioKindOnServer(town.id, scenarioKind)
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) townSound.click()
    return res
  }

  async function updateHd2dWorldSettings(payload: {
    hd2dTopology?: string
    seed?: string
    weather?: 'sunny' | 'rainy'
    minutesOfDay?: number
  }): Promise<boolean> {
    if (!deps.activeTown()) return false
    const ok = await deps.dispatchCommand({ type: 'update_hd2d_world', ...payload })
    if (ok) {
      townSound.sealContract()
      deps.sceneVersion.value += 1
    }
    return ok
  }

  return {
    updateHd2dWorldSettings,
    toggleLorebookBinding,
    inviteDfCharacter,
    runSkillCheck,
    submitAccusation,
    saveTownCustomLore,
    upgradeBuildingPlot,
    replacePlotImage,
    clearPlotImage,
    generateTownArt,
    saveCustomZoneMap,
    switchTownZone,
    inviteTownVisitor,
    postTownBulletin,
    changeStoryteller,
    changeScenarioKind,
  }
}
