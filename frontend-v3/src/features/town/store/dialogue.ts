import { speechLocale } from '@/i18n/speechLocale'
import { ref } from 'vue'
import type { AppLocale } from '@/lib/i18n'
import {
  exportNpcToDfCard,
  sendTownDialogue,
  sendTownSandboxChat,
  uploadCustomPortrait,
} from '../api'
import type { TownCopy } from '../copy'
import { townSound } from '../sound'
import type {
  DialogueMessage,
  TownContract,
  TownNpc,
  TownSaveData,
} from '../types'
import type { PendingContractOffer } from './storeTypes'

export interface DialogueDeps {
  activeTown: () => TownSaveData | null
  activeNpc: () => TownNpc | null
  activeNpcId: { value: string | null }
  bookOpen: { value: boolean }
  serverOnline: { value: boolean }
  activeShareCode: { value: string }
  locale: { value: AppLocale }
  copy: () => TownCopy
  itemLabel: (itemId: string) => string
  dispatchCommand: (command: Record<string, unknown>, tx?: number, ty?: number) => Promise<boolean>
  applyServerState: (next: TownSaveData | null | undefined) => void
  persist: () => void
  bumpScene: () => void
  sceneVersion: { value: number }
  avatarSpriteUrl: { value: string }
  godDirectorOpen: { value: boolean }
  pendingContract: { value: PendingContractOffer | null }
  notify: (msg: string) => void
}

export function createDialogue(deps: DialogueDeps) {
  const dialogueSending = ref(false)
  const dialogueHistory = ref<Record<string, DialogueMessage[]>>({})
  const sandboxNpcId = ref<string | null>(null)
  const sandboxDisguise = ref('')
  const sandboxSending = ref(false)
  const sandboxMessages = ref<Array<{ id: string; role: 'user' | 'assistant'; text: string; innerThought?: string }>>([])

  function openDialogue(npcId: string) {
    const town = deps.activeTown()
    if (!town) return
    const npc = town.npcs.find(n => n.id === npcId)
    if (!npc) return
    townSound.pageFlip()
    deps.bookOpen.value = false
    deps.activeNpcId.value = npcId
    if (!dialogueHistory.value[npcId] || dialogueHistory.value[npcId].length === 0) {
      dialogueHistory.value[npcId] = [
        {
          id: `greet-${Date.now()}`,
          sender: 'npc',
          text: npc.greeting || deps.copy().greetings[npc.greetingKey] || '',
          expression: npc.mood,
        },
      ]
    }
  }

  async function sendDialogue(text: string) {
    const town = deps.activeTown()
    const npc = deps.activeNpc()
    const clean = text.trim()
    if (!town || !npc || !clean || dialogueSending.value) return
    const list = dialogueHistory.value[npc.id] ?? []
    list.push({ id: `p-${Date.now()}`, sender: 'player', text: clean })
    dialogueHistory.value[npc.id] = [...list]
    dialogueSending.value = true

    try {
      if (deps.serverOnline.value) {
        const res = await sendTownDialogue(
          town.id,
          {
            npcId: npc.id,
            message: clean,
            language: deps.locale.value,
          },
          deps.activeShareCode.value,
        )
        if (res.state) deps.applyServerState(res.state)
        if (res.providerMode === 'llm' && res.reply) {
          dialogueHistory.value[npc.id] = [
            ...dialogueHistory.value[npc.id],
            {
              id: `n-${Date.now()}`,
              sender: 'npc',
              text: res.reply,
              expression: res.expression,
              badge: deps.copy().dialogueAiBadgeLlm(res.model || 'LLM', res.loreHitCount),
            },
          ]
          townSound.click()
          if (res.proposeContract) draftContractForActiveNpc()
          return
        }
      }
    } catch {
      // Graceful fallback below
    } finally {
      dialogueSending.value = false
    }

    // Fallback structured local reply when no DF LLM provider is configured
    const copy = deps.copy()
    const lower = clean.toLowerCase()
    const wantName = deps.itemLabel(npc.wantsItemId)
    const marketPrice = town.market.find(m => m.itemId === npc.wantsItemId)?.price ?? 35
    let reply = ''
    if (lower.includes('合作') || lower.includes('合同') || lower.includes('契约') || lower.includes('deal') || lower.includes('contract')) {
      reply = copy.npcReplies.contractPrompt(wantName, Math.round(marketPrice * 1.45))
    } else if (lower.includes('价') || lower.includes('卖') || lower.includes('钱') || lower.includes('price')) {
      reply = copy.npcReplies.priceInquiry(wantName, marketPrice)
    } else if (town.weather === 'rainy') {
      reply = copy.npcReplies.rainComment
    } else {
      const other = town.npcs.find(n => n.id !== npc.id)?.name ?? npc.name
      reply = copy.npcReplies.friendlyChat(other)
    }
    dialogueHistory.value[npc.id] = [
      ...dialogueHistory.value[npc.id],
      {
        id: `n-${Date.now() + 1}`,
        sender: 'npc',
        text: reply,
        expression: npc.mood,
        badge: copy.dialogueAiBadgeFallback,
      },
    ]
    townSound.click()
  }

  function giftActiveNpc() {
    const npc = deps.activeNpc()
    if (!npc) return
    void deps.dispatchCommand({ type: 'gift', npcId: npc.id }, npc.tx, npc.ty)
  }

  function draftContractForActiveNpc() {
    const town = deps.activeTown()
    const npc = deps.activeNpc()
    if (!town || !npc) return
    townSound.pageFlip()
    const itemName = deps.itemLabel(npc.wantsItemId)
    const marketPrice = town.market.find(m => m.itemId === npc.wantsItemId)?.price ?? 35
    const payout = Math.round(marketPrice * 1.45)
    deps.pendingContract.value = {
      npcId: npc.id,
      npcName: npc.name,
      title: `${npc.name} · ${itemName}`,
      terms: `${npc.name} · ${itemName} (+${payout}G / day)`,
      dailyPayoutGold: payout,
      supplyItemId: npc.wantsItemId,
      supplyQtyPerDay: 1,
      days: 5,
    }
  }

  async function signPendingContract() {
    const offer = deps.pendingContract.value
    if (!offer) return
    deps.pendingContract.value = null
    const ok = await deps.dispatchCommand({
      type: 'sign_contract',
      npcId: offer.npcId,
      title: offer.title,
      terms: offer.terms,
      dailyPayoutGold: offer.dailyPayoutGold,
      supplyItemId: offer.supplyItemId,
      days: offer.days,
    })
    const town = deps.activeTown()
    if (!ok && town) {
      const contract: TownContract = {
        id: `ct-${Date.now().toString(36)}`,
        npcId: offer.npcId,
        npcName: offer.npcName,
        title: offer.title,
        terms: offer.terms,
        dailyPayoutGold: offer.dailyPayoutGold,
        supplyItemId: offer.supplyItemId,
        supplyQtyPerDay: 1,
        daysRemaining: offer.days,
        signedDay: town.day,
        status: 'active',
      }
      town.contracts.unshift(contract)
      townSound.sealContract()
      deps.bumpScene()
    }
  }

  async function updateNpcProfile(
    npcId: string,
    patch: {
      name?: string
      roleTitle?: string
      personality?: string
      greeting?: string
      avatarUrl?: string
      spriteSheetUrl?: string
    },
  ) {
    const ok = await deps.dispatchCommand({ type: 'update_npc_profile', npcId, ...patch })
    if (ok) {
      const npc = deps.activeTown()?.npcs.find((n) => n.id === npcId)
      townSound.click()
      deps.sceneVersion.value += 1
      deps.notify(deps.copy().v2.profileSavedToast(npc?.name || npcId))
      return true
    }
    return false
  }

  async function updatePlayerProfile(patch: {
    name?: string
    avatarUrl?: string
    spriteSheetUrl?: string
  }) {
    if (patch.spriteSheetUrl !== undefined) {
      deps.avatarSpriteUrl.value = patch.spriteSheetUrl
    }
    const town = deps.activeTown()
    if (town?.playerProfile) {
      if (patch.name) town.playerProfile.name = patch.name
      if (patch.avatarUrl) town.playerProfile.avatarUrl = patch.avatarUrl
      if (patch.spriteSheetUrl) town.playerProfile.spriteSheetUrl = patch.spriteSheetUrl
    }
    const ok = await deps.dispatchCommand({ type: 'update_player_profile', ...patch })
    if (ok) {
      townSound.sealContract()
      deps.sceneVersion.value += 1
      return true
    }
    deps.persist()
    deps.sceneVersion.value += 1
    return false
  }

  async function uploadCustomPortraitFile(file: File): Promise<string | null> {
    try {
      const res = await uploadCustomPortrait(file)
      return res.ok ? res.portraitUrl : null
    } catch {
      return null
    }
  }

  function openSandboxChat(npcId: string) {
    sandboxNpcId.value = npcId
    if (!sandboxDisguise.value) {
      sandboxDisguise.value = deps.copy().v2.sandboxDisguises[0] || 'Traveler'
    }
    sandboxMessages.value = []
    deps.godDirectorOpen.value = true
    townSound.pageFlip()
  }

  async function sendSandboxMessage(text: string) {
    const town = deps.activeTown()
    const npcId = sandboxNpcId.value
    const clean = text.trim()
    if (!town || !npcId || !clean || sandboxSending.value) return
    sandboxSending.value = true
    const history = sandboxMessages.value.map((m) => ({ role: m.role, content: m.text }))
    sandboxMessages.value.push({ id: `sb-u-${Date.now()}`, role: 'user', text: clean })
    try {
      const res = await sendTownSandboxChat(
        town.id,
        {
          npcId,
          disguise: sandboxDisguise.value || deps.copy().v2.sandboxDisguises[0] || 'Traveler',
          message: clean,
          history,
          language: deps.locale.value,
        },
        deps.activeShareCode.value,
      )
      if (res.ok) {
        sandboxMessages.value.push({
          id: `sb-a-${Date.now()}`,
          role: 'assistant',
          text: res.reply,
          innerThought: res.innerThought || undefined,
        })
      }
    } finally {
      sandboxSending.value = false
    }
  }

  function speakNpcLine(text: string) {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) return
    try {
      window.speechSynthesis.cancel()
      const utter = new SpeechSynthesisUtterance(text.replace(/["“”]/g, ''))
      utter.lang = speechLocale(deps.locale.value)
      utter.rate = 1.02
      window.speechSynthesis.speak(utter)
    } catch {
      // Ignore unsupported speech synthesis environments
    }
  }

  async function exportNpcCard(npcId: string) {
    const town = deps.activeTown()
    if (!town) return
    try {
      const res = await exportNpcToDfCard(town.id, npcId)
      const blob = new Blob([JSON.stringify(res.card, null, 2)], { type: 'application/json' })
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = `${String(res.card.character_name || npcId)}.df-character.json`
      a.click()
      URL.revokeObjectURL(a.href)
      townSound.sealContract()
      deps.notify(deps.copy().exportNpcToast(String(res.card.character_name || npcId)))
    } catch {
      // Ignore offline
    }
  }

  return {
    dialogueSending,
    dialogueHistory,
    sandboxNpcId,
    sandboxDisguise,
    sandboxSending,
    sandboxMessages,
    openDialogue,
    sendDialogue,
    giftActiveNpc,
    draftContractForActiveNpc,
    signPendingContract,
    updateNpcProfile,
    updatePlayerProfile,
    exportNpcCard,
    openSandboxChat,
    sendSandboxMessage,
    uploadCustomPortraitFile,
    speakNpcLine,
  }
}
