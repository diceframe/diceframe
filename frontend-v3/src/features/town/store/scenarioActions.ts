import { ref } from 'vue'
import {
  applyMapTemplateOnServer,
  confrontNpcOnServer,
  deleteMapTemplateOnServer,
  fetchMapTemplatesOnServer,
  mutateDecorPropOnServer,
  runBattleRoyaleActionOnServer,
  runCouncilActionOnServer,
  runRelicActionOnServer,
  runWerewolfActionOnServer,
  saveMapTemplateOnServer,
  updateSocialLinkOnServer,
} from '../api'
import type { TownCopy } from '../copy'
import { townSound } from '../sound'
import type { TownMapTemplate, TownPropKind, TownSaveData } from '../types'

export interface ScenarioActionsDeps {
  activeTown: () => TownSaveData | null
  activeShareCode: { value: string }
  copy: () => TownCopy
  notify: (msg: string) => void
  applyServerState: (next: TownSaveData | null | undefined) => void
  sceneVersion: { value: number }
  avatarMode: { value: boolean }
  avatarSpriteUrl: { value: string }
}

export function createScenarioActions(deps: ScenarioActionsDeps) {
  const mapTemplates = ref<TownMapTemplate[]>([])

  async function confrontNpc(npcId: string, clueId: string) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await confrontNpcOnServer(town.id, { npcId, clueId }, deps.activeShareCode.value)
    if (res.state) deps.applyServerState(res.state)
    if (res.ok && res.record) {
      townSound.sealContract()
      const msg = deps.copy().v4.confrontOutcomeLabels[res.record.outcome] || res.record.outcome
      deps.notify(`${res.record.npcName}: ${msg}`)
    }
    return res
  }

  async function runCouncilAction(payload: { action: 'lobby' | 'next_phase' | 'reset'; candidateId?: string; targetNpcId?: string }) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await runCouncilActionOnServer(town.id, payload, deps.activeShareCode.value)
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      townSound.click()
      if (payload.action === 'lobby') {
        deps.notify(res.succeeded ? deps.copy().v4.councilLobbySuccess : deps.copy().v4.councilLobbyFail)
      }
    }
    return res
  }

  async function runRelicAction(payload: { action: 'trade' | 'steal' | 'ally'; targetNpcId?: string }) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await runRelicActionOnServer(town.id, payload, deps.activeShareCode.value)
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      townSound.sealContract()
      deps.notify(res.succeeded ? deps.copy().v4.relicActionSuccess : deps.copy().v4.relicActionFail)
    } else if (res.code === 'not_enough_gold') {
      deps.notify(deps.copy().v4.relicNotEnoughGold)
    }
    return res
  }

  async function runWerewolfAction(payload: { action: 'next_phase' | 'toggle_hide' | 'reset'; targetNpcId?: string; hideRoles?: boolean }) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await runWerewolfActionOnServer(town.id, payload, deps.activeShareCode.value)
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      townSound.sealContract()
      deps.sceneVersion.value += 1
    }
    return res
  }

  async function runBattleRoyaleAction(payload: { action: 'advance_ring' | 'reset' }) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await runBattleRoyaleActionOnServer(town.id, payload, deps.activeShareCode.value)
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      townSound.sealContract()
      deps.sceneVersion.value += 1
    }
    return res
  }

  async function setSocialLink(payload: {
    action: 'possess' | 'unpossess' | 'follow' | 'unfollow' | 'appoint' | 'cancel_appointment'
    npcId?: string
    locationId?: string
    targetMinutes?: number
  }) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await updateSocialLinkOnServer(town.id, payload, deps.activeShareCode.value)
    if (res.state) {
      deps.applyServerState(res.state)
      if (payload.action === 'possess' && payload.npcId) {
        const target = res.state.npcs.find((n) => n.id === payload.npcId)
        if (target?.spriteSheetUrl) deps.avatarSpriteUrl.value = target.spriteSheetUrl
        deps.avatarMode.value = true
        deps.notify(deps.copy().v4.socialPossessedToast(target?.name || payload.npcId))
      } else if (payload.action === 'unpossess') {
        const homeSheet = res.state.playerProfile?.spriteSheetUrl
        if (homeSheet) deps.avatarSpriteUrl.value = homeSheet
        deps.notify(deps.copy().v4.socialUnpossessedToast)
      } else if (payload.action === 'follow' && payload.npcId) {
        const target = res.state.npcs.find((n) => n.id === payload.npcId)
        deps.avatarMode.value = true
        deps.notify(deps.copy().v4.socialFollowToast(target?.name || payload.npcId))
      } else if (payload.action === 'appoint') {
        deps.notify(deps.copy().v4.socialAppointToast)
      }
      deps.sceneVersion.value += 1
    }
    return res
  }

  async function placeWorldProp(payload: {
    kind: TownPropKind
    label: string
    imageUrl?: string
    x: number
    y: number
    rotY?: number
    scale?: number
  }) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await mutateDecorPropOnServer(town.id, { action: 'add', ...payload })
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      townSound.click()
      deps.sceneVersion.value += 1
      deps.notify(deps.copy().v4.propPlacedToast)
    } else if (res.code === 'prop_too_close') {
      deps.notify(deps.copy().v4.propTooCloseToast)
    }
    return res
  }

  async function renameWorldProp(propId: string, label: string) {
    const town = deps.activeTown()
    if (!town || !label.trim()) return null
    const res = await mutateDecorPropOnServer(town.id, {
      action: 'rename',
      id: propId,
      label: label.trim(),
    })
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      townSound.click()
      deps.sceneVersion.value += 1
      deps.notify(deps.copy().v4.hd2dPropRenamedToast)
    }
    return res
  }

  async function removeWorldProp(propId: string) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await mutateDecorPropOnServer(town.id, { action: 'remove', id: propId })
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      townSound.click()
      deps.sceneVersion.value += 1
    }
    return res
  }

  async function clearAllWorldProps() {
    const town = deps.activeTown()
    if (!town) return null
    const res = await mutateDecorPropOnServer(town.id, { action: 'clear_all' })
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      townSound.click()
      deps.sceneVersion.value += 1
      deps.notify(deps.copy().v4.hd2dTemplateClearedToast)
    }
    return res
  }

  async function refreshMapTemplates() {
    try {
      mapTemplates.value = await fetchMapTemplatesOnServer()
    } catch {
      // Offline fallback
    }
  }

  async function saveCurrentAsMapTemplate(name: string, description = '') {
    const town = deps.activeTown()
    if (!town || !name.trim()) return null
    const res = await saveMapTemplateOnServer({
      name: name.trim(),
      description: description.trim(),
      townId: town.id,
    })
    if (res.ok) {
      if (res.templates) mapTemplates.value = res.templates
      townSound.sealContract()
      deps.notify(deps.copy().v4.hd2dTemplateSavedToast)
    }
    return res
  }

  async function applyTownMapTemplate(templateId: string, replaceExisting = true, applySeed = false) {
    const town = deps.activeTown()
    if (!town) return null
    const res = await applyMapTemplateOnServer(town.id, {
      templateId,
      replaceExisting,
      applySeed,
    })
    if (res.state) deps.applyServerState(res.state)
    if (res.ok) {
      townSound.sealContract()
      deps.sceneVersion.value += 1
      deps.notify(deps.copy().v4.hd2dTemplateAppliedToast)
    }
    return res
  }

  async function deleteTownMapTemplate(templateId: string) {
    const res = await deleteMapTemplateOnServer(templateId)
    if (res.ok) {
      if (res.templates) mapTemplates.value = res.templates
      townSound.click()
      deps.notify(deps.copy().v4.hd2dTemplateDeletedToast)
    }
    return res
  }

  return {
    mapTemplates,
    refreshMapTemplates,
    saveCurrentAsMapTemplate,
    applyTownMapTemplate,
    deleteTownMapTemplate,
    confrontNpc,
    runCouncilAction,
    runRelicAction,
    runWerewolfAction,
    runBattleRoyaleAction,
    setSocialLink,
    placeWorldProp,
    renameWorldProp,
    removeWorldProp,
    clearAllWorldProps,
  }
}
