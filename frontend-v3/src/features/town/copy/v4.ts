import type { TownCopyV4Core } from './v4-core'
import { enV4Core, zhV4Core } from './v4-core'
import type { TownCopyV4EndingWizard } from './v4-ending-wizard'
import { enV4EndingWizard, zhV4EndingWizard } from './v4-ending-wizard'
import type { TownCopyV4Forge } from './v4-forge'
import { enV4Forge, zhV4Forge } from './v4-forge'
import type { TownCopyV4Cast } from './v4-cast'
import { enV4Cast, zhV4Cast } from './v4-cast'
import type { TownCopyV4Story } from './v4-story'
import { enV4Story, zhV4Story } from './v4-story'
import type { TownCopyV4PropsArt } from './v4-props-art'
import { enV4PropsArt, zhV4PropsArt } from './v4-props-art'
import type { TownCopyV4WorldFeed } from './v4-world-feed'
import { enV4WorldFeed, zhV4WorldFeed } from './v4-world-feed'
import type { TownCopyV4Hd2dGames } from './v4-hd2d-games'
import { enV4Hd2dGames, zhV4Hd2dGames } from './v4-hd2d-games'
import type { TownCopyV4Hd2dForge } from './v4-hd2d-forge'
import { enV4Hd2dForge, zhV4Hd2dForge } from './v4-hd2d-forge'

export interface TownCopyV4 extends TownCopyV4Core, TownCopyV4EndingWizard, TownCopyV4Forge, TownCopyV4Cast, TownCopyV4Story, TownCopyV4PropsArt, TownCopyV4WorldFeed, TownCopyV4Hd2dGames, TownCopyV4Hd2dForge {}

export const zhV4: TownCopyV4 = {
  ...zhV4Core,
  ...zhV4EndingWizard,
  ...zhV4Forge,
  ...zhV4Cast,
  ...zhV4Story,
  ...zhV4PropsArt,
  ...zhV4WorldFeed,
  ...zhV4Hd2dGames,
  ...zhV4Hd2dForge,
}

export const enV4: TownCopyV4 = {
  ...enV4Core,
  ...enV4EndingWizard,
  ...enV4Forge,
  ...enV4Cast,
  ...enV4Story,
  ...enV4PropsArt,
  ...enV4WorldFeed,
  ...enV4Hd2dGames,
  ...enV4Hd2dForge,
}
