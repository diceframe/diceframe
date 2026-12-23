import { ref } from 'vue'
import { beforeEach, describe, expect, it } from 'vitest'
import type { TownCopy } from '../copy'
import { handleCommandFeedback } from '../store/commandFeedback'
import {
  resolveItemIconName,
  resolveItemLabel,
  resolveLandmarkLabel,
  resolveNpcPersonalityText,
  resolveNpcRoleLabel,
} from '../store/labels'
import {
  buildSceneVisualSig,
  loadOnboardingDismissed,
  loadPersistedSaves,
  loadUiScale,
  loadUiTheme,
  saveOnboardingDismissed,
  saveUiScale,
  saveUiTheme,
  writePersistedSaves,
} from '../store/persistence'
import type { MineReport } from '../store/storeTypes'
import { canPlaceAtTile, isWalkableTile } from '../store/worldTiles'
import { townSound } from '../sound'
import type { TownNpc, TownSaveData } from '../types'

const copy = {
  items: { wheat: 'Wheat' },
  structures: { square: 'Town Square' },
  roles: { mayor: 'Mayor' },
  personalities: { kind: 'Kind' },
} as unknown as TownCopy

function makeTown(overrides: Partial<TownSaveData> = {}): TownSaveData {
  return {
    width: 4,
    height: 4,
    tiles: ['grass', 'grass', 'water', 'grass', 'grass', 'bridge', 'grass', 'grass', 'grass', 'grass', 'grass', 'grass', 'grass', 'grass', 'grass', 'grass'],
    structures: [{ id: 's1', kind: 'house', tx: 2, ty: 0, width: 2, height: 2 }],
    crops: {},
    playerTx: 0,
    playerTy: 0,
    ...overrides,
  } as unknown as TownSaveData
}

describe('town store labels', () => {
  it('resolves item and landmark labels with theme overrides and fallbacks', () => {
    const town = {
      themeLabels: {
        items: { wheat: 'Golden Wheat' },
        landmarks: { square: 'Plaza' },
      },
    } as unknown as TownSaveData
    expect(resolveItemLabel('wheat', town, copy)).toBe('Golden Wheat')
    expect(resolveItemLabel('wheat', null, copy)).toBe('Wheat')
    expect(resolveItemLabel('missing', null, copy)).toBe('missing')
    expect(resolveLandmarkLabel('square', town, copy)).toBe('Plaza')
    expect(resolveLandmarkLabel('square', null, copy)).toBe('Town Square')
    expect(resolveLandmarkLabel('other', null, copy)).toBe('other')
  })

  it('resolves npc role and personality with copy fallbacks', () => {
    const npc = { roleKey: 'mayor', personalityKey: 'kind' } as unknown as TownNpc
    expect(resolveNpcRoleLabel(npc, copy)).toBe('Mayor')
    expect(resolveNpcPersonalityText(npc, copy)).toBe('Kind')
    expect(
      resolveNpcRoleLabel({ ...npc, roleTitle: 'Elder' } as unknown as TownNpc, copy),
    ).toBe('Elder')
    expect(
      resolveNpcPersonalityText({ ...npc, personality: 'Grumpy' } as unknown as TownNpc, copy),
    ).toBe('Grumpy')
    expect(
      resolveNpcRoleLabel({ roleKey: 'unknown' } as unknown as TownNpc, copy),
    ).toBe('unknown')
    expect(
      resolveNpcPersonalityText({ personalityKey: 'unknown' } as unknown as TownNpc, copy),
    ).toBe('')
  })

  it('maps known item ids to icons and defaults to bag', () => {
    expect(resolveItemIconName('seed_wheat')).toBe('seed')
    expect(resolveItemIconName('river_fish')).toBe('fish')
    expect(resolveItemIconName('unlisted')).toBe('bag')
  })
})

describe('town world tile helpers', () => {
  it('checks walkability against bounds, water and structures', () => {
    const town = makeTown()
    expect(isWalkableTile(null, 0, 0)).toBe(false)
    expect(isWalkableTile(town, -1, 0)).toBe(false)
    expect(isWalkableTile(town, 4, 0)).toBe(false)
    expect(isWalkableTile(town, 0, 0)).toBe(true)
    expect(isWalkableTile(town, 2, 0)).toBe(false)
    expect(isWalkableTile(town, 3, 1)).toBe(false)
    expect(isWalkableTile(town, 2, 1)).toBe(false)
    expect(isWalkableTile(town, 1, 1)).toBe(true)
  })

  it('checks placement zone, player tile, bridges, structures and crops', () => {
    const town = makeTown({ crops: { '1,2': { itemId: 'wheat', stage: 0 } } as unknown as TownSaveData['crops'] })
    expect(canPlaceAtTile(null, 1, 1)).toBe(false)
    expect(canPlaceAtTile(town, 0, 1)).toBe(false)
    expect(canPlaceAtTile(town, 3, 1)).toBe(false)
    expect(canPlaceAtTile(town, 2, 0)).toBe(false)
    expect(canPlaceAtTile(town, 2, 1)).toBe(false)
    expect(canPlaceAtTile(town, 1, 1)).toBe(false)
    expect(canPlaceAtTile(town, 1, 2)).toBe(false)
    expect(canPlaceAtTile(town, 2, 2)).toBe(true)
    expect(canPlaceAtTile(town, 2, 3)).toBe(false)
  })
})

describe('town store persistence helpers', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('loads and saves ui preferences with safe fallbacks', () => {
    expect(loadUiTheme()).toBe('obsidian')
    saveUiTheme('parchment')
    expect(loadUiTheme()).toBe('parchment')
    localStorage.setItem('diceframe_town_ui_theme_v1', 'unknown')
    expect(loadUiTheme()).toBe('obsidian')

    expect(loadUiScale()).toBe(1)
    saveUiScale(0.8)
    expect(loadUiScale()).toBe(0.8)
    localStorage.setItem('diceframe_town_ui_scale_v1', '9')
    expect(loadUiScale()).toBe(1)

    expect(loadOnboardingDismissed()).toBe(false)
    saveOnboardingDismissed()
    expect(loadOnboardingDismissed()).toBe(true)
  })

  it('loads persisted town saves defensively', () => {
    expect(loadPersistedSaves()).toEqual([])
    localStorage.setItem('diceframe_town_saves_v1', 'not-json')
    expect(loadPersistedSaves()).toEqual([])
    localStorage.setItem('diceframe_town_saves_v1', JSON.stringify({ not: 'array' }))
    expect(loadPersistedSaves()).toEqual([])
    const saves = [{ id: 'town-1' }] as unknown as TownSaveData[]
    writePersistedSaves(saves)
    expect(loadPersistedSaves()).toEqual(saves)
  })

  it('builds a stable scene signature that changes with scene state', () => {
    const base = makeTown({
      id: 'town-1',
      npcs: [{ id: 'npc-1', spriteSheetUrl: 'a.png' }] as unknown as TownSaveData['npcs'],
      decorProps: [],
    } as Partial<TownSaveData>)
    const first = buildSceneVisualSig(base)
    expect(buildSceneVisualSig({ ...base })).toBe(first)
    expect(buildSceneVisualSig({ ...base, activeZoneId: 'other' })).not.toBe(first)
    const moved = {
      ...base,
      decorProps: [{ id: 'p1', kind: 'lamp', x: 1, y: 2 }],
    } as unknown as TownSaveData
    expect(buildSceneVisualSig(moved)).not.toBe(first)
  })
})

describe('town command feedback dispatcher', () => {
  beforeEach(() => {
    townSound.enabled = false
  })

  function makeDeps() {
    const notifications: string[] = []
    const floatings: Array<{ tx: number; ty: number; text: string; color: string }> = []
    const lastMineReport = ref<MineReport | null>(null)
    return {
      notifications,
      floatings,
      lastMineReport,
      deps: {
        copy: () => ({
          toasts: {
            harvested: (label: string, qty: number) => `${label}x${qty}`,
            tilled: 'tilled',
            needSeed: 'need seed',
          },
          bondTrustLowToast: (required: number) => `trust ${required}`,
          mineReportToast: (floor: number, lootText: string, bonusGold: number) =>
            `floor ${floor} ${lootText} ${bonusGold}`,
        }) as unknown as TownCopy,
        activeTown: () => null,
        itemLabel: (itemId: string) => `L(${itemId})`,
        notify: (msg: string) => notifications.push(msg),
        pushFloating: (tx: number, ty: number, text: string, color = '#fff7d6') =>
          floatings.push({ tx, ty, text, color }),
        lastMineReport,
      },
    }
  }

  it('notifies and floats harvest feedback using params and fallback coordinates', () => {
    const { notifications, floatings, deps } = makeDeps()
    handleCommandFeedback(
      { ok: true, code: 'harvested', params: { itemId: 'wheat', qty: 3, tx: 2, ty: 4 } },
      undefined,
      undefined,
      deps,
    )
    expect(notifications).toEqual(['L(wheat)x3'])
    expect(floatings).toEqual([{ tx: 2, ty: 4, text: '+3 L(wheat)', color: '#a7f3d0' }])
  })

  it('maps failure codes and trust gates', () => {
    const { notifications, deps } = makeDeps()
    handleCommandFeedback({ ok: false, code: 'trust_too_low', params: { required: 70 } }, undefined, undefined, deps)
    handleCommandFeedback({ ok: false, code: 'need_seed', params: {} }, undefined, undefined, deps)
    handleCommandFeedback({ ok: false, code: 'unknown_code', params: {} }, undefined, undefined, deps)
    expect(notifications).toEqual(['trust 70', 'need seed'])
  })

  it('stores the latest mine report and formats loot entries', () => {
    const { notifications, lastMineReport, deps } = makeDeps()
    handleCommandFeedback(
      {
        ok: true,
        code: 'mine_explored',
        params: { floor: 2, loot: { iron_ore: 2, crystal: 1 }, eventCode: 'vein_rich', bonusGold: 10 },
      },
      undefined,
      undefined,
      deps,
    )
    expect(lastMineReport.value).toEqual({
      floor: 2,
      loot: { iron_ore: 2, crystal: 1 },
      eventCode: 'vein_rich',
      bonusGold: 10,
    })
    expect(notifications).toEqual(['floor 2 L(iron_ore)×2 · L(crystal)×1 10'])
  })
})
