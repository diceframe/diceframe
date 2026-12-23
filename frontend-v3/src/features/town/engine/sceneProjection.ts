import { useTownStore } from '../store'
import type { MinimapEntityDot, OverlayAnchor } from '../types'
import type { TownSceneHost } from './sceneHost'

export function publishProjectionFrame(host: TownSceneHost): void {
  const store = useTownStore()
  const town = store.activeTown
  if (!town) return

  const cam = host.cameras.main
  const wv = cam.worldView
  const zoom = cam.zoom
  const dpr = host.getBackingDpr()
  const cssZoom = zoom / dpr
  const now = Date.now()
  const bubbles = store.activeBubbleMap

  const anchors: OverlayAnchor[] = []
  const dots: MinimapEntityDot[] = []

  for (const npc of town.npcs) {
    const sp = host.npcSprites.get(npc.id)
    if (!sp || !sp.visible) continue
    const sx = (sp.x - wv.x) * cssZoom
    const sy = (sp.y - host.metrics.headOffsetPx - wv.y) * cssZoom
    const activeB = bubbles[npc.id]
    const bubbleValid = Boolean(activeB && activeB.expiresAt > now)
    anchors.push({
      id: npc.id,
      name: npc.name,
      roleTitle: store.npcRoleLabel(npc),
      screenX: sx,
      screenY: sy,
      zoom: cssZoom,
      isSpeaking: bubbleValid,
      isFollowed: store.followedNpcId === npc.id,
      mood: npc.mood,
      statusText: npc.statusText || '',
      bubbleSpeech: bubbleValid ? activeB.speech : '',
      bubbleThought: bubbleValid ? activeB.innerThought : '',
    })
    dots.push({
      id: npc.id,
      nx: sp.x / host.mapW,
      ny: sp.y / host.mapH,
      color: npc.accentColor || '#60a5fa',
      isSpeaking: bubbleValid,
      isFollowed: store.followedNpcId === npc.id,
    })
  }

  if (store.avatarMode && host.playerSprite) {
    const playerSprite = host.playerSprite
    dots.push({
      id: 'player',
      nx: playerSprite.x / host.mapW,
      ny: playerSprite.y / host.mapH,
      color: '#22c55e',
      isPlayer: true,
    })

    // Find nearest interactable NPC or interactive object within 145px for diegetic [E] prompt
    let bestDist = 145
    let bestTarget: {
      targetType: 'npc' | 'object'
      targetId: string
      name: string
      screenX: number
      screenY: number
    } | null = null
    for (const npc of town.npcs) {
      const sp = host.npcSprites.get(npc.id)
      if (!sp) continue
      const d = Math.hypot(sp.x - playerSprite.x, sp.y - playerSprite.y)
      if (d < bestDist) {
        bestDist = d
        bestTarget = {
          targetType: 'npc',
          targetId: npc.id,
          name: npc.name,
          screenX: (sp.x - wv.x) * cssZoom,
          screenY: (sp.y - host.metrics.headOffsetPx - wv.y) * cssZoom,
        }
      }
    }
    for (const obj of town.interactiveObjects ?? []) {
      const pos = host.mapManager.getObjectInteractionPosition(obj.id)
      if (!pos) continue
      const ox = pos.x
      const oy = pos.y
      const d = Math.hypot(ox - playerSprite.x, oy - playerSprite.y)
      if (d < bestDist) {
        bestDist = d
        bestTarget = {
          targetType: 'object',
          targetId: obj.id,
          name: obj.name,
          screenX: (ox - wv.x) * cssZoom,
          screenY: (oy - 32 - wv.y) * cssZoom,
        }
      }
    }
    store.nearbyInteractable = bestTarget
  } else if (store.nearbyInteractable !== null) {
    store.nearbyInteractable = null
  }

  store.updateProjectionFrame(anchors, dots, {
    x: Math.max(0, wv.x / host.mapW),
    y: Math.max(0, wv.y / host.mapH),
    w: Math.min(1, wv.width / host.mapW),
    h: Math.min(1, wv.height / host.mapH),
    zoom: cssZoom,
  })
}
