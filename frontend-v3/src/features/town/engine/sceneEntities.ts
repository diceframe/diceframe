import type Phaser from 'phaser'
import { useTownStore } from '../store'
import { townSound } from '../sound'
import type { TownNpc } from '../types'
import { CharacterSprite, type FacingDirection } from './CharacterSprite'
import { DEFAULT_FALLBACK_SHEET, resolveNpcSheetUrl, resolveSceneThemeKey, sheetKeyForUrl } from './sceneAssets'
import type { TownSceneHost } from './sceneHost'
import { ensurePortraitTokenLoaded, ensureSheetLoaded } from './sceneTextures'

type TownActiveSpotlight = NonNullable<
  NonNullable<ReturnType<typeof useTownStore>['activeTown']>['activeSpotlight']
>

export function spawnOrSyncNpcs(host: TownSceneHost): void {
  const store = useTownStore()
  const town = store.activeTown
  if (!town) return

  host.lastNpcCount = town.npcs.length
  const seen = new Set<string>()

  const themeKey = resolveSceneThemeKey(town.themeId)
  town.npcs.forEach((npc: TownNpc, idx: number) => {
    seen.add(npc.id)
    const wantsToken = Boolean(npc.avatarUrl && (npc.spriteSheetUrl?.startsWith('token:') || !npc.spriteSheetUrl))
    const sheetUrl = resolveNpcSheetUrl(npc, themeKey, idx)
    const sheetKey = sheetKeyForUrl(sheetUrl)

    let sp = host.npcSprites.get(npc.id)
    if (!sp) {
      const startPos = resolveInitialNpcPos(host, npc)
      sp = new CharacterSprite(host, startPos.x, startPos.y, {
        characterId: npc.id,
        textureKey: sheetKey,
        metrics: host.metrics,
      })
      sp.currentLocationId = npc.locationId || 'main_area'
      sp.on('pointerdown', (pointer: Phaser.Input.Pointer) => {
        if (pointer.leftButtonDown()) {
          host.isDragging = false
          host.dragMoved = false
          store.inspectNpc(npc.id, true)
          townSound.click()
        }
      })
      host.entityLayer.add(sp)
      host.npcSprites.set(npc.id, sp)
      host.npcIdleCooldown.set(npc.id, 3.2 + (idx % 5) * 1.3)
    }

    if (wantsToken && npc.avatarUrl) {
      ensurePortraitTokenLoaded(host, npc.avatarUrl, npc.accentColor || '#d4a656', (tk) => sp?.applyTokenTexture(tk))
    } else if (host.textures.exists(sheetKey)) {
      sp.applyLoadedSheet(sheetKey)
    } else {
      ensureSheetLoaded(host, sheetUrl, (loadedKey) => sp?.applyLoadedSheet(loadedKey))
    }
  })

  for (const [id, sp] of Array.from(host.npcSprites.entries())) {
    if (!seen.has(id)) {
      sp.destroy()
      host.npcSprites.delete(id)
    }
  }
}

export function resolveInitialNpcPos(host: TownSceneHost, npc: TownNpc): { x: number; y: number } {
  if (typeof npc.pixelX === 'number' && typeof npc.pixelY === 'number' && npc.pixelX > 0 && npc.pixelY > 0) {
    const g = host.mapManager.pixelToGrid(npc.pixelX, npc.pixelY)
    const safe = host.mapManager.findNearestWalkable(g.gx, g.gy, 24)
    if (safe) return host.mapManager.gridToPixel(safe.gx, safe.gy)
  }
  return host.mapManager.getRandomWalkablePointInLocation(npc.locationId || 'main_area')
}

export function spawnPlayerAvatar(host: TownSceneHost): void {
  const store = useTownStore()
  const sheetUrl = store.avatarSpriteUrl || DEFAULT_FALLBACK_SHEET
  host.lastAvatarSheetUrl = sheetUrl
  const sheetKey = sheetKeyForUrl(sheetUrl)

  const centerGrid = host.mapManager.pixelToGrid(host.mapW * 0.48, host.mapH * 0.56)
  const safe = host.mapManager.findNearestWalkable(centerGrid.gx, centerGrid.gy, 40)
  const pos = safe ? host.mapManager.gridToPixel(safe.gx, safe.gy) : { x: host.mapW * 0.5, y: host.mapH * 0.56 }

  host.playerSprite?.destroy()
  host.playerSprite = new CharacterSprite(host, pos.x, pos.y, {
    characterId: '__player_avatar__',
    textureKey: sheetKey,
    metrics: host.metrics,
  })
  host.entityLayer.add(host.playerSprite)
  host.playerSprite.setVisible(store.avatarMode)
  if (sheetUrl.startsWith('token:')) {
    const portraitUrl = sheetUrl.slice('token:'.length)
    if (portraitUrl) {
      ensurePortraitTokenLoaded(host, portraitUrl, '#34d399', (tk) => host.playerSprite?.applyTokenTexture(tk))
    }
  } else {
    ensureSheetLoaded(host, sheetUrl, (k) => host.playerSprite?.applyLoadedSheet(k))
  }
}

export function choreographSpotlight(host: TownSceneHost): void {
  const store = useTownStore()
  const town = store.activeTown
  if (!town) return

  // Replay mode sync
  if (store.replayMode) {
    if (store.replayIndex !== host.lastReplayIdx) {
      host.lastReplayIdx = store.replayIndex
      const frame = town.timelineHistory?.[store.replayIndex]
      if (frame?.event) {
        stageEventChoreography(host, frame.event)
      }
    }
    return
  }
  host.lastReplayIdx = -1

  const ev = town.activeSpotlight
  if (!ev || ev.id === host.lastSpotlightId) return
  host.lastSpotlightId = ev.id
  stageEventChoreography(host, ev)
}

export function stageEventChoreography(host: TownSceneHost, ev: TownActiveSpotlight): void {
  const spA = host.npcSprites.get(ev.speakerAId)
  const spB = host.npcSprites.get(ev.speakerBId)

  // Pick meeting point from updated NPC story coordinates, spotlight location, or midpoint
  const storeTown = useTownStore().activeTown
  const npcAData = storeTown?.npcs.find((n) => n.id === ev.speakerAId)
  let anchor: { x: number; y: number }
  if (npcAData && typeof npcAData.pixelX === 'number' && typeof npcAData.pixelY === 'number' && npcAData.pixelX > 0) {
    const g = host.mapManager.pixelToGrid(npcAData.pixelX, npcAData.pixelY)
    const safe = host.mapManager.findNearestWalkable(g.gx, g.gy, 16)
    anchor = safe ? host.mapManager.gridToPixel(safe.gx, safe.gy) : { x: npcAData.pixelX, y: npcAData.pixelY }
  } else if (ev.locationId !== 'main_area') {
    anchor = host.mapManager.getRandomWalkablePointInLocation(ev.locationId)
  } else if (spA && spB) {
    anchor = { x: (spA.x + spB.x) * 0.5, y: (spA.y + spB.y) * 0.5 }
  } else {
    anchor = host.mapManager.getRandomWalkablePointInLocation('main_area')
  }

  // Generous dialogue spacing so sprites stand face-to-face cleanly without crowding
  const { posA, posB } = host.mapManager.findDialoguePairPositions(anchor, host.metrics.spriteHeight * 1.05)

  if (spA) {
    host.npcIdleCooldown.set(spA.characterId, 12)
    spA.currentLocationId = ev.locationId
    const pA = host.pathfinder.findPath(spA.x, spA.y, posA.x, posA.y)
    if (pA && pA.length > 0) {
      spA.setPath(pA, () => {
        if (spB) spA.faceTowards(spB.x, spB.y)
      })
    } else {
      spA.setPosition(posA.x, posA.y)
      spA.setDepth(posA.y)
      if (spB) spA.faceTowards(spB.x, spB.y)
    }
  }

  if (spB) {
    host.npcIdleCooldown.set(spB.characterId, 12)
    spB.currentLocationId = ev.locationId
    const pB = host.pathfinder.findPath(spB.x, spB.y, posB.x, posB.y)
    if (pB && pB.length > 0) {
      spB.setPath(pB, () => {
        if (spA) spB.faceTowards(spA.x, spA.y)
      })
    } else {
      spB.setPosition(posB.x, posB.y)
      spB.setDepth(posB.y)
      if (spA) spB.faceTowards(spA.x, spA.y)
    }
  }

  // Move ambient bystanders simultaneously to real rooms, coordinates, or interactive objects
  for (const mv of ev.ambientMoves ?? []) {
    const sp = host.npcSprites.get(mv.npcId)
    if (!sp || mv.npcId === ev.speakerAId || mv.npcId === ev.speakerBId) continue
    const mvAny = mv as { npcId: string; locationId?: string; objectId?: string; pixelX?: number; pixelY?: number }
    let goal: { x: number; y: number } | null = null
    if (typeof mvAny.pixelX === 'number' && typeof mvAny.pixelY === 'number') {
      const g = host.mapManager.pixelToGrid(mvAny.pixelX, mvAny.pixelY)
      const safe = host.mapManager.findNearestWalkable(g.gx, g.gy, 16)
      if (safe) goal = host.mapManager.gridToPixel(safe.gx, safe.gy)
    } else if (mvAny.objectId) {
      goal = host.mapManager.getObjectInteractionPosition(mvAny.objectId)
    } else if (mvAny.locationId) {
      goal = host.mapManager.getRandomWalkablePointInLocation(mvAny.locationId)
    }
    if (!goal) continue
    const p = host.pathfinder.findPath(sp.x, sp.y, goal.x, goal.y)
    if (p && p.length > 0) {
      sp.currentLocationId = mvAny.locationId || sp.currentLocationId
      sp.setPath(p)
      host.npcIdleCooldown.set(sp.characterId, 9)
    }
  }
}

export function updateNpcs(host: TownSceneHost, dt: number): void {
  const store = useTownStore()
  const town = store.activeTown
  const ev = town?.activeSpotlight
  const npcDataById = new Map((town?.npcs ?? []).map((n) => [n.id, n]))
  const possessId = town?.socialLinks?.possessNpcId || ''
  const companionId = town?.socialLinks?.companionNpcId || ''

  for (const [id, sp] of host.npcSprites.entries()) {
    // Possess mode: hide AI double while player walks in their shoes!
    if (possessId && id === possessId && store.avatarMode) {
      sp.setVisible(false)
      continue
    }
    sp.setVisible(true)

    // Companion Follow mode ("Come with me"): smoothly follow player avatar!
    if (companionId && id === companionId && store.avatarMode && host.playerSprite) {
      const dx = host.playerSprite.x - sp.x
      const dy = host.playerSprite.y - sp.y
      const dist = Math.hypot(dx, dy)
      if (dist > 64) {
        const step = Math.min(dist - 52, 138 * dt)
        const nx = sp.x + (dx / dist) * step
        const ny = sp.y + (dy / dist) * step
        sp.setPath([{ x: nx, y: ny }])
        sp.stepMovement(dt, 1.35)
      } else {
        sp.faceTowards(host.playerSprite.x, host.playerSprite.y)
      }
      continue
    }

    const isStar = Boolean(ev && (id === ev.speakerAId || id === ev.speakerBId))
    sp.stepMovement(dt, isStar ? 1.25 : 0.82)

    if (!sp.isMoving) {
      if (isStar && ev) {
        const otherId = id === ev.speakerAId ? ev.speakerBId : ev.speakerAId
        const other = host.npcSprites.get(otherId)
        if (other && !other.isMoving) sp.faceTowards(other.x, other.y)
        continue
      }
      const rem = (host.npcIdleCooldown.get(id) ?? 5) - dt
      if (rem <= 0) {
        host.npcIdleCooldown.set(id, 5.5 + Math.random() * 6.5)
        // Schedule & Rain-Shelter driven pathfinding (my_ai_town + Smallville behavior!)
        const nData = npcDataById.get(id)
        const goalLoc = nData?.currentGoal?.targetLocationId
        if (goalLoc && goalLoc !== sp.currentLocationId) {
          const dest = host.mapManager.getRandomWalkablePointInLocation(goalLoc)
          const pGoal = host.pathfinder.findPath(sp.x, sp.y, dest.x, dest.y)
          if (pGoal && pGoal.length > 0 && pGoal.length <= 72) {
            sp.currentLocationId = goalLoc
            sp.setPath(pGoal)
            continue
          }
        }
        const near = host.mapManager.getRandomWalkablePointNear(sp.x, sp.y, 240)
        if (near) {
          const p = host.pathfinder.findPath(sp.x, sp.y, near.x, near.y)
          if (p && p.length > 0 && p.length <= 28) {
            sp.setPath(p)
          }
        }
      } else {
        host.npcIdleCooldown.set(id, rem)
      }
    }
  }
}

export function updatePlayer(host: TownSceneHost, dt: number): void {
  const store = useTownStore()
  if (!host.playerSprite) return

  host.playerSprite.setVisible(store.avatarMode)
  if (store.avatarSpriteUrl && store.avatarSpriteUrl !== host.lastAvatarSheetUrl) {
    host.lastAvatarSheetUrl = store.avatarSpriteUrl
    if (store.avatarSpriteUrl.startsWith('token:')) {
      const portraitUrl = store.avatarSpriteUrl.slice('token:'.length)
      if (portraitUrl) {
        ensurePortraitTokenLoaded(host, portraitUrl, '#34d399', (tk) => host.playerSprite?.applyTokenTexture(tk))
      }
    } else {
      ensureSheetLoaded(host, store.avatarSpriteUrl, (k) => host.playerSprite?.applyLoadedSheet(k))
    }
  }
  if (!store.avatarMode) return

  const blocked =
    store.bookOpen ||
    Boolean(store.activeNpcId) ||
    store.godDirectorOpen ||
    store.worldIntroOpen ||
    store.dfImportOpen ||
    store.diceCheckOpen ||
    store.worldForgeOpen ||
    store.aiSetupOpen ||
    store.endingModalOpen ||
    document.activeElement?.tagName === 'INPUT' ||
    document.activeElement?.tagName === 'TEXTAREA'

  let vx = 0
  let vy = 0
  if (!blocked) {
    if (host.keys.A.isDown || host.keys.LEFT.isDown) vx -= 1
    if (host.keys.D.isDown || host.keys.RIGHT.isDown) vx += 1
    if (host.keys.W.isDown || host.keys.UP.isDown) vy -= 1
    if (host.keys.S.isDown || host.keys.DOWN.isDown) vy += 1
  }

  if (vx !== 0 || vy !== 0) {
    if (host.playerSprite.hasPath()) {
      host.playerSprite.clearPathOnly()
    }
    const speed = Math.max(170, host.metrics.spriteHeight * 1.45)
    const len = Math.hypot(vx, vy)
    const nx = host.playerSprite.x + (vx / len) * speed * dt
    const ny = host.playerSprite.y + (vy / len) * speed * dt
    let moved = false
    if (host.mapManager.isPixelWalkable(nx, ny)) {
      host.playerSprite.setPosition(nx, ny)
      moved = true
    } else if (host.mapManager.isPixelWalkable(nx, host.playerSprite.y)) {
      host.playerSprite.x = nx
      moved = true
    } else if (host.mapManager.isPixelWalkable(host.playerSprite.x, ny)) {
      host.playerSprite.y = ny
      moved = true
    }
    const dir: FacingDirection =
      Math.abs(vx) >= Math.abs(vy) ? (vx < 0 ? 'left' : 'right') : vy < 0 ? 'up' : 'down'
    if (moved) {
      host.playerSprite.playWalk(dir)
      host.playerSprite.setDepth(host.playerSprite.y)
      host.playerKbMoving = true
      host.stepSoundTimer -= dt
      if (host.stepSoundTimer <= 0) {
        townSound.step()
        host.stepSoundTimer = 0.28
      }
    } else {
      host.playerKbMoving = false
      host.playerSprite.setIdle(dir)
    }
  } else if (host.playerSprite.hasPath()) {
    host.playerKbMoving = false
    host.playerSprite.stepMovement(dt, 1.35)
  } else if (host.playerKbMoving) {
    host.playerKbMoving = false
    host.playerSprite.setIdle(host.playerSprite.facing)
  }
}
