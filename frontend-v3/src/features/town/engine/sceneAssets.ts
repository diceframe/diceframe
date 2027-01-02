import type { TownNpc } from '../types'

const FALLBACK_SHEETS_BY_WORLD: Record<string, string[]> = {
  qingyun: [
    '/shared-assets/town-assets/worlds/qingyun/characters/shen_shuang/spritesheet.webp',
    '/shared-assets/town-assets/worlds/qingyun/characters/hua_niang/spritesheet.webp',
    '/shared-assets/town-assets/worlds/qingyun/characters/su_mochen/spritesheet.webp',
    '/shared-assets/town-assets/worlds/qingyun/characters/gu_qing/spritesheet.webp',
    '/shared-assets/town-assets/worlds/qingyun/characters/lu_weng/spritesheet.webp',
    '/shared-assets/town-assets/worlds/qingyun/characters/a_zhu/spritesheet.webp',
    '/shared-assets/town-assets/worlds/qingyun/characters/liu_shan/spritesheet.webp',
  ],
  mistbrook: [
    '/shared-assets/town-assets/worlds/mistbrook/characters/aelin/spritesheet.webp',
    '/shared-assets/town-assets/worlds/mistbrook/characters/maeve/spritesheet.webp',
    '/shared-assets/town-assets/worlds/mistbrook/characters/orik/spritesheet.webp',
    '/shared-assets/town-assets/worlds/mistbrook/characters/clara/spritesheet.webp',
    '/shared-assets/town-assets/worlds/mistbrook/characters/bram/spritesheet.webp',
    '/shared-assets/town-assets/worlds/mistbrook/characters/finn/spritesheet.webp',
    '/shared-assets/town-assets/worlds/mistbrook/characters/raven/spritesheet.webp',
  ],
}

export const DEFAULT_FALLBACK_SHEET = FALLBACK_SHEETS_BY_WORLD.qingyun[0]

export const BUILTIN_PROP_URLS: Record<string, string> = {
  bench: '/shared-assets/town-assets/props/bench.webp',
  campfire: '/shared-assets/town-assets/props/campfire.webp',
  stall: '/shared-assets/town-assets/props/stall.webp',
  noticeboard: '/shared-assets/town-assets/props/noticeboard.webp',
  lantern_post: '/shared-assets/town-assets/props/lantern_post.webp',
}

export interface RainDrop {
  x: number
  y: number
  len: number
  speed: number
}

export function resolveNpcSheetUrl(npc: TownNpc, themeId: string, idx: number): string {
  const raw = (npc.spriteSheetUrl || '').trim()
  if (raw && !raw.includes('/worlds/bianjing/') && !raw.includes('/worlds/pixel_hamlet/')) {
    return raw
  }
  const pool = FALLBACK_SHEETS_BY_WORLD[themeId] ?? FALLBACK_SHEETS_BY_WORLD.mistbrook
  const shortId = npc.id.replace(/^npc-/, '')
  const matched = pool.find((u) => u.includes(`/characters/${shortId}/`))
  return matched || pool[idx % pool.length]
}

export function sheetKeyForUrl(url: string): string {
  let h = 2166136261
  for (let i = 0; i < url.length; i++) {
    h ^= url.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return `wx21_${(h >>> 0).toString(36)}`
}

export function resolveSceneThemeKey(themeId: string | undefined): 'qingyun' | 'mistbrook' {
  return themeId === 'qingyun' || themeId === 'bianjing' ? 'qingyun' : 'mistbrook'
}

export function resolveTmjUrl(rawTmj: string, themeKey: string): string {
  return rawTmj && !rawTmj.includes('/worlds/bianjing/') && !rawTmj.includes('/worlds/pixel_hamlet/')
    ? rawTmj
    : `/shared-assets/town-assets/worlds/${themeKey}/map.tmj`
}

export function resolveBackgroundUrl(rawBg: string, themeKey: string, fallbackUrl: string): string {
  return rawBg &&
    !rawBg.includes('/worlds/bianjing/') &&
    !rawBg.includes('/worlds/pixel_hamlet/') &&
    !rawBg.includes('/world_map.png')
    ? rawBg
    : fallbackUrl
}

export function propTargetHeight(kind: string): number {
  return kind === 'stall'
    ? 112
    : kind === 'lantern_post'
      ? 96
      : kind === 'noticeboard'
        ? 84
        : kind === 'campfire'
          ? 72
          : 66
}
