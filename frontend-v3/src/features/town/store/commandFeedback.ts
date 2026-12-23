import type { Ref } from 'vue'
import type { TownCopy } from '../copy'
import { townSound } from '../sound'
import type { TownCommandResult, TownSaveData } from '../types'
import type { MineReport } from './storeTypes'

export interface CommandFeedbackDeps {
  copy: () => TownCopy
  activeTown: () => TownSaveData | null
  itemLabel: (itemId: string) => string
  notify: (msg: string) => void
  pushFloating: (tx: number, ty: number, text: string, color?: string) => void
  lastMineReport: Ref<MineReport | null>
}

export function handleCommandFeedback(
  res: TownCommandResult,
  tx: number | undefined,
  ty: number | undefined,
  deps: CommandFeedbackDeps,
) {
  const copy = deps.copy()
  const p = res.params ?? {}
  if (res.questsCompleted && res.questsCompleted.length > 0) {
    const q = res.questsCompleted[0]
    townSound.sealContract()
    deps.notify(copy.questCompletedToast(q.title, q.rewardGold))
    return
  }
  if (!res.ok) {
    if (res.code === 'trust_too_low') {
      deps.notify(copy.bondTrustLowToast(Number(p.required || 55)))
      return
    }
    const errMap: Record<string, string> = {
      no_stamina: copy.toasts.noStamina,
      need_seed: copy.toasts.needSeed,
      need_soil: copy.toasts.needSoil,
      cannot_plant_here: copy.toasts.cannotPlantHere,
      blocked_tile: copy.toasts.blockedTile,
      not_enough_gold: copy.toasts.notEnoughGold,
      not_enough_items: copy.toasts.notEnoughItems,
    }
    if (errMap[res.code]) deps.notify(errMap[res.code])
    return
  }

  const ptX = Number(p.tx ?? tx ?? deps.activeTown()?.playerTx ?? 7)
  const ptY = Number(p.ty ?? ty ?? deps.activeTown()?.playerTy ?? 11)

  switch (res.code) {
    case 'harvested': {
      const label = deps.itemLabel(String(p.itemId || 'wheat'))
      const qty = Number(p.qty || 2)
      townSound.harvest()
      deps.notify(copy.toasts.harvested(label, qty))
      deps.pushFloating(ptX, ptY, `+${qty} ${label}`, '#a7f3d0')
      break
    }
    case 'tilled':
      townSound.till()
      deps.notify(copy.toasts.tilled)
      deps.pushFloating(ptX, ptY, '-4', '#f3d19c')
      break
    case 'watered':
      townSound.water()
      deps.notify(copy.toasts.watered)
      deps.pushFloating(ptX, ptY, '+H2O', '#93c5fd')
      break
    case 'planted':
      townSound.place()
      deps.pushFloating(ptX, ptY, '+1', '#bbf7d0')
      break
    case 'placed': {
      const label = deps.itemLabel(String(p.itemId || ''))
      townSound.place()
      deps.notify(copy.toasts.placed(label))
      deps.pushFloating(ptX, ptY, `+ ${label}`, '#ffe08a')
      break
    }
    case 'sold':
      townSound.coin()
      deps.notify(copy.toasts.sold(deps.itemLabel(String(p.itemId || '')), Number(p.gold || 0)))
      break
    case 'bought':
      townSound.coin()
      deps.notify(copy.toasts.bought(deps.itemLabel(String(p.itemId || '')), Number(p.gold || 0)))
      break
    case 'crafted':
      townSound.harvest()
      deps.notify(copy.toasts.crafted(deps.itemLabel(String(p.itemId || 'ale'))))
      break
    case 'ate_food': {
      townSound.harvest()
      const base = copy.toasts.recoveredStamina(Number(p.amount || 20))
      deps.notify(p.diminished ? `${base}${copy.foodDiminishedHint}` : base)
      break
    }
    case 'gifted':
      townSound.harvest()
      deps.notify(copy.toasts.gifted(String(p.npcName || '')))
      deps.pushFloating(ptX, ptY, '+10', '#fda4af')
      break
    case 'caravan_won':
      townSound.sealContract()
      deps.notify(copy.caravanWonToast(Number(p.earned || 0), Number(p.playerBid || 0), Number(p.rivalBid || 0)))
      break
    case 'caravan_lost':
      townSound.click()
      deps.notify(copy.caravanLostToast(Number(p.playerBid || 0), Number(p.rivalBid || 0)))
      break
    case 'project_finished':
      townSound.sealContract()
      deps.notify(copy.projectCompletedBadge(String(p.customName || '')))
      break
    case 'project_contributed':
      townSound.place()
      break
    case 'fished': {
      const label = deps.itemLabel(String(p.itemId || 'river_fish'))
      const qty = Number(p.qty || 1)
      townSound.water()
      if (p.perfect) {
        deps.notify(copy.fishingPerfectToast(label, qty))
        deps.pushFloating(ptX, ptY, `+${qty} ${label}`, '#fde047')
      } else {
        deps.notify(copy.fishedToast(label))
        deps.pushFloating(ptX, ptY, `+1 ${label}`, '#93c5fd')
      }
      break
    }
    case 'mined': {
      const label = deps.itemLabel(String(p.itemId || 'iron_ore'))
      const qty = Number(p.qty || 1)
      townSound.till()
      deps.notify(copy.minedToast(label, qty))
      deps.pushFloating(ptX, ptY, `+${qty} ${label}`, '#fcd34d')
      break
    }
    case 'mine_explored': {
      const floor = Number(p.floor || 1)
      const loot = (p.loot ?? {}) as Record<string, number>
      const eventCode = String(p.eventCode || 'vein_normal')
      const bonusGold = Number(p.bonusGold || 0)
      deps.lastMineReport.value = { floor, loot, eventCode, bonusGold }
      const lootText = Object.entries(loot)
        .map(([k, v]) => `${deps.itemLabel(k)}×${v}`)
        .join(' · ')
      if (bonusGold > 0) townSound.coin()
      else townSound.till()
      deps.notify(copy.mineReportToast(floor, lootText, bonusGold))
      break
    }
    case 'shelf_listed': {
      const label = deps.itemLabel(String(p.itemId || ''))
      townSound.place()
      deps.notify(copy.shopListedToast(label, Number(p.qty || 1), Number(p.price || 0)))
      break
    }
    case 'shelf_removed':
      townSound.click()
      break
    case 'shop_settled': {
      const soldCount = Number(p.soldCount || 0)
      const earned = Number(p.earned || 0)
      const repDelta = Number(p.repDelta || 0)
      if (soldCount > 0) {
        townSound.coin()
        deps.notify(copy.shopSettledToast(soldCount, earned, repDelta))
      } else {
        townSound.click()
        deps.notify(copy.shopSettledEmptyToast)
      }
      break
    }
    case 'festival_judged': {
      const won = Boolean(p.won)
      const prize = Number(p.prize || 0)
      const pScore = Number(p.playerScore || 0)
      const rScore = Number(p.rivalScore || 0)
      townSound.sealContract()
      deps.notify(
        won
          ? copy.festivalWonToast(prize, pScore, rScore)
          : copy.festivalLostToast(prize, pScore, rScore),
      )
      break
    }
    case 'bond_upgraded': {
      const bondKey = String(p.bond || 'best_friend')
      const bondLabel = copy.bondLabels[bondKey] ?? bondKey
      townSound.sealContract()
      deps.notify(copy.bondUpgradedToast(String(p.npcName || ''), bondLabel))
      break
    }
    case 'god_event_applied': {
      const rawKind = String(p.eventKind || '')
      const cardTitle = copy.v2.godEventCards.find((c) => c.kind === rawKind)?.title
      const legacyLabel = copy.godEvents[rawKind as keyof typeof copy.godEvents]
      const label = cardTitle || legacyLabel || rawKind
      townSound.sealContract()
      deps.notify(copy.godEventToast(label))
      break
    }
    case 'tool_upgraded':
      townSound.sealContract()
      deps.notify(copy.toolUpgradedToast(Number(p.level || 2)))
      break
    case 'mail_claimed':
      townSound.coin()
      deps.notify(copy.mailboxClaimedToast(Number(p.gold || 0)))
      break
    case 'contract_signed':
      townSound.sealContract()
      deps.notify(copy.contractSignedNotice(String(p.npcName || '')))
      break
    case 'new_day':
      if (Number(p.payout || 0) > 0) townSound.coin()
      else townSound.harvest()
      deps.notify(copy.toasts.newDay(Number(p.day || 1), Number(p.payout || 0)))
      break
    case 'weather_changed':
    case 'sandbox_painted':
    case 'sandbox_placed':
    case 'sandbox_cleared':
      townSound.place()
      break
  }
}
