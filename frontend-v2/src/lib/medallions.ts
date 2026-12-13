export type MedallionId =
  | 'character'
  | 'party'
  | 'scene'
  | 'gm'
  | 'dice'
  | 'explore'
  | 'talk'
  | 'combat'

const MEDALLION_FILES: Record<MedallionId, string> = {
  character: 'character.webp',
  party: 'party.webp',
  scene: 'scene.webp',
  gm: 'gm.svg',
  dice: 'dice.svg',
  explore: 'scene.webp',
  talk: 'talk.svg',
  combat: 'combat.svg',
}

export function medallionUrl(id: MedallionId): string {
  const base = (import.meta.env.BASE_URL || '/').replace(/\/?$/, '/')
  return `${base}ui/medallions/${MEDALLION_FILES[id]}`
}
