export interface FloatingFeedback {
  id: number
  tx: number
  ty: number
  text: string
  color: string
}

export interface PendingContractOffer {
  npcId: string
  npcName: string
  title: string
  terms: string
  dailyPayoutGold: number
  supplyItemId: string
  supplyQtyPerDay: number
  days: number
}

export interface MineReport {
  floor: number
  loot: Record<string, number>
  eventCode: string
  bonusGold: number
}
