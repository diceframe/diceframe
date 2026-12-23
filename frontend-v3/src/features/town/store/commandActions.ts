import {
  toggleTownShareCode,
  uploadCustom21FrameSprite,
} from '../api'
import type { TownCopy } from '../copy'
import { townSound } from '../sound'
import type { TownSaveData } from '../types'

export interface CommandActionsDeps {
  activeTown: () => TownSaveData | null
  copy: () => TownCopy
  notify: (msg: string) => void
  dispatchCommand: (command: Record<string, unknown>, tx?: number, ty?: number) => Promise<boolean>
  applyServerState: (next: TownSaveData | null | undefined) => void
  fishingOpen: { value: boolean }
}

export function createCommandActions(deps: CommandActionsDeps) {
  function toggleWeather() {
    void deps.dispatchCommand({ type: 'toggle_weather' })
  }

  async function sleepToNextDay() {
    await deps.dispatchCommand({ type: 'sleep' })
  }

  function tradeItem(itemId: string, mode: 'buy' | 'sell') {
    void deps.dispatchCommand({ type: 'trade', itemId, mode })
  }

  function craftAle() {
    void deps.dispatchCommand({ type: 'craft' })
  }

  function craftRecipe(recipeId: string) {
    void deps.dispatchCommand({ type: 'craft', recipeId })
  }

  async function completeFishing(perfect: boolean) {
    deps.fishingOpen.value = false
    await deps.dispatchCommand({ type: 'fish_complete', perfect })
  }

  async function exploreMine(floor: number) {
    await deps.dispatchCommand({ type: 'mine_explore', floor })
  }

  function listOnShelf(itemId: string, qty: number, price: number) {
    void deps.dispatchCommand({ type: 'shelf_list', itemId, qty, price })
  }

  function removeFromShelf(slotId: string) {
    void deps.dispatchCommand({ type: 'shelf_remove', slotId })
  }

  function runShopTick() {
    void deps.dispatchCommand({ type: 'shop_tick' })
  }

  function submitFestival(itemId: string) {
    void deps.dispatchCommand({ type: 'festival_submit', itemId })
  }

  function deepenBond(npcId: string) {
    void deps.dispatchCommand({ type: 'deepen_bond', npcId })
  }

  function triggerGodEvent(
    eventKind: 'festival_now' | 'caravan_now' | 'gold_rush' | 'blessing_rain' | 'anonymous_letter' | 'secret_rumor',
    customText = '',
  ) {
    void deps.dispatchCommand({ type: 'god_event', eventKind, customText })
  }

  async function uploadCustomSpriteFile(file: File) {
    return uploadCustom21FrameSprite(file)
  }

  async function sendWhisper(npcId: string, text: string) {
    const clean = text.trim()
    if (!clean) return false
    const ok = await deps.dispatchCommand({ type: 'whisper', npcId, text: clean })
    if (ok) {
      const npc = deps.activeTown()?.npcs.find((n) => n.id === npcId)
      townSound.sealContract()
      deps.notify(deps.copy().v2.whisperSentToast(npc?.name || npcId))
      return true
    }
    return false
  }

  function eatBerry(itemId = 'berry') {
    void deps.dispatchCommand({ type: 'eat', itemId })
  }

  function dismissWelcome() {
    const town = deps.activeTown()
    if (town?.welcomeBanner) {
      town.welcomeBanner.dismissed = true
    }
    void deps.dispatchCommand({ type: 'dismiss_welcome' })
  }

  function submitCaravanBid(unitPrice: number) {
    void deps.dispatchCommand({ type: 'caravan_bid', unitPrice })
  }

  function contributeProject(customName: string) {
    void deps.dispatchCommand({ type: 'project_contribute', wood: 4, gold: 40, customName })
  }

  function upgradeTools() {
    void deps.dispatchCommand({ type: 'upgrade_tool' })
  }

  function claimMail(mailId: string) {
    void deps.dispatchCommand({ type: 'claim_mail', mailId })
  }

  async function updateShareStatus(disable = false) {
    const town = deps.activeTown()
    if (!town) return
    try {
      const res = await toggleTownShareCode(town.id, disable)
      if (res.state) deps.applyServerState(res.state)
      townSound.click()
    } catch {
      // Ignore if offline
    }
  }

  async function copyShareLink() {
    const town = deps.activeTown()
    if (!town?.shareCode || typeof window === 'undefined') return
    const url = `${window.location.origin}${window.location.pathname}#/town/play/${encodeURIComponent(town.id)}?share=${encodeURIComponent(town.shareCode)}`
    try {
      await navigator.clipboard.writeText(url)
      townSound.coin()
      deps.notify(deps.copy().shareCopiedToast)
    } catch {
      deps.notify(url)
    }
  }

  function toggleSandbox() {
    void deps.dispatchCommand({ type: 'toggle_sandbox' })
  }

  return {
    toggleWeather,
    sleepToNextDay,
    tradeItem,
    craftAle,
    craftRecipe,
    completeFishing,
    exploreMine,
    listOnShelf,
    removeFromShelf,
    runShopTick,
    submitFestival,
    deepenBond,
    triggerGodEvent,
    uploadCustomSpriteFile,
    sendWhisper,
    eatBerry,
    dismissWelcome,
    submitCaravanBid,
    contributeProject,
    upgradeTools,
    claimMail,
    updateShareStatus,
    copyShareLink,
    toggleSandbox,
  }
}
