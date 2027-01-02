import type { TownSaveData, TownWardrobeItem } from '../types'

const SHICHEN_HOURS = ['子时', '丑时', '寅时', '卯时', '辰时', '巳时', '午时', '未时', '申时', '酉时', '戌时', '亥时']

export function formatTownClock(
  town: Pick<TownSaveData, 'minutesOfDay' | 'timeFormat'> | null | undefined,
): string {
  if (!town) return '08:00'
  const m = Math.floor(town.minutesOfDay) % 1440
  const hh = String(Math.floor(m / 60)).padStart(2, '0')
  const mm = String(m % 60).padStart(2, '0')
  if (town.timeFormat === 'ancient_chinese') {
    const idx = Math.floor(((m + 60) % 1440) / 120)
    const half = ((m + 60) % 120) < 60 ? '初' : '正'
    return `${SHICHEN_HOURS[idx]}${half} · ${hh}:${mm}`
  }
  return `${hh}:${mm}`
}

export function townClockWeatherIcon(
  town: Pick<TownSaveData, 'weather' | 'minutesOfDay'> | null | undefined,
): 'sun' | 'moon' | 'rain' {
  if (!town) return 'sun'
  if (town.weather === 'rainy') return 'rain'
  const m = Math.floor(town.minutesOfDay) % 1440
  return m >= 1170 || m < 345 ? 'moon' : 'sun'
}

export function formatTownLocation(
  town: Pick<TownSaveData, 'locations' | 'themeLabels'> | null | undefined,
  locId: string,
  regionNames: Record<string, string>,
): string {
  if (!town) return locId
  const loc = town.locations?.find((l) => l.id === locId)
  if (loc?.name) return loc.name
  return town.themeLabels?.landmarks?.[locId] || regionNames[locId] || locId
}

export function minimapBackgroundUrl(
  town: Pick<TownSaveData, 'mapUrl' | 'thumbnailUrl' | 'themeId'> | null | undefined,
  hd2dMinimapUrl: string,
): string {
  if (!town) return ''
  if (hd2dMinimapUrl) return hd2dMinimapUrl
  if (town.mapUrl?.startsWith('/api/town/custom-maps/')) return town.mapUrl
  return (
    town.thumbnailUrl ||
    town.mapUrl ||
    `/shared-assets/town-assets/worlds/${town.themeId || 'qingyun'}/thumbnail.jpg`
  )
}

export function orderedWardrobeList(
  wardrobe: TownWardrobeItem[],
  currentWorldId: string,
): TownWardrobeItem[] {
  const list = [...wardrobe]
  list.sort((a, b) => {
    const aSame = a.worldId === currentWorldId ? 0 : 1
    const bSame = b.worldId === currentWorldId ? 0 : 1
    return aSame - bSame
  })
  return list
}
