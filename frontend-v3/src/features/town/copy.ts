import type { AppLocale as Locale } from '@/lib/i18n'
import type { TownCopyLobby } from './copy/lobby'
import { enLobby, zhLobby } from './copy/lobby'
import type { TownCopyWorld } from './copy/world'
import { enWorld, zhWorld } from './copy/world'
import type { TownCopyInventory } from './copy/inventory'
import { enInventory, zhInventory } from './copy/inventory'
import type { TownCopyDialogue } from './copy/dialogue'
import { enDialogue, zhDialogue } from './copy/dialogue'
import type { TownCopyV2 } from './copy/v2'
import { enV2, zhV2 } from './copy/v2'
import type { TownCopyV4 } from './copy/v4'
import { enV4, zhV4 } from './copy/v4'

export interface TownCopy extends TownCopyLobby, TownCopyWorld, TownCopyInventory, TownCopyDialogue {
  v2: TownCopyV2
  v4: TownCopyV4
}

const zhCN: TownCopy = {
  ...zhLobby,
  ...zhWorld,
  ...zhInventory,
  ...zhDialogue,
  v2: zhV2,
  v4: zhV4,
}

const en: TownCopy = {
  ...enLobby,
  ...enWorld,
  ...enInventory,
  ...enDialogue,
  v2: enV2,
  v4: enV4,
}

export function getTownCopy(locale: Locale): TownCopy {
  if (locale === 'zh-CN') return zhCN
  return en
}
