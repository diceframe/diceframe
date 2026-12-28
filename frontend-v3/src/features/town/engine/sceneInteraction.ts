import Phaser from 'phaser'
import { useTownStore } from '../store'
import { townSound } from '../sound'
import type { TownSceneHost } from './sceneHost'

export function setupPointerControls(host: TownSceneHost): void {
  const store = useTownStore()
  const cam = host.cameras.main
  if (typeof host.input.addPointer === 'function') {
    host.input.addPointer(1)
  }

  const activePointers = new Map<number, { x: number; y: number }>()
  let lastPinchDist = 0
  let hadPinch = false

  function readPinchDist(): number {
    if (activePointers.size < 2) return 0
    const iter = activePointers.values()
    const a = iter.next().value
    const b = iter.next().value
    if (!a || !b) return 0
    return Math.hypot(b.x - a.x, b.y - a.y)
  }

  function releasePointer(pointerId: number): { wasPinch: boolean } {
    activePointers.delete(pointerId)
    if (activePointers.size < 2) {
      lastPinchDist = 0
    } else {
      lastPinchDist = readPinchDist()
    }
    const wasPinch = hadPinch
    if (activePointers.size === 0) {
      hadPinch = false
    }
    return { wasPinch }
  }

  host.input.on('pointerdown', (pointer: Phaser.Input.Pointer, over: Phaser.GameObjects.GameObject[]) => {
    const isTouch = Boolean(pointer.wasTouch)
    if (isTouch || pointer.leftButtonDown()) {
      activePointers.set(pointer.id, { x: pointer.x, y: pointer.y })
      if (activePointers.size >= 2) {
        host.isDragging = false
        host.dragMoved = true
        hadPinch = true
        lastPinchDist = readPinchDist()
        return
      }
    }
    if (!pointer.leftButtonDown() && !isTouch) return
    if (over.length > 0) return
    host.isDragging = true
    host.dragMoved = false
    host.dragStartX = pointer.x
    host.dragStartY = pointer.y
    host.camStartX = cam.scrollX
    host.camStartY = cam.scrollY
  })

  host.input.on('pointermove', (pointer: Phaser.Input.Pointer) => {
    if (activePointers.has(pointer.id)) {
      activePointers.set(pointer.id, { x: pointer.x, y: pointer.y })
    }
    if (activePointers.size >= 2) {
      const dist = readPinchDist()
      if (lastPinchDist > 10 && dist > 10) {
        const dpr = host.getBackingDpr()
        host.targetZoom = Math.max(host.minZoom, Math.min(1.85 * dpr, host.targetZoom * (dist / lastPinchDist)))
      }
      lastPinchDist = dist
      return
    }
    if (host.ready && !host.isDragging) {
      updateInteractiveHover(host, cam.getWorldPoint(pointer.x, pointer.y))
    }
    if (!host.isDragging || !pointer.isDown) return
    const dx = pointer.x - host.dragStartX
    const dy = pointer.y - host.dragStartY
    if (Math.hypot(dx, dy) > 5) {
      host.dragMoved = true
      if (store.followedNpcId) store.followedNpcId = null
      cam.scrollX = host.camStartX - dx / cam.zoom
      cam.scrollY = host.camStartY - dy / cam.zoom
    }
  })

  host.input.on('pointerup', (pointer: Phaser.Input.Pointer) => {
    const { wasPinch } = releasePointer(pointer.id)
    const wasDrag = host.dragMoved
    host.isDragging = false
    host.dragMoved = false
    if (!host.ready || wasDrag || wasPinch || pointer.rightButtonReleased()) return
    if (store.bookOpen || store.activeNpcId || store.godDirectorOpen || store.worldIntroOpen || store.dfImportOpen) {
      return
    }
    const wp = cam.getWorldPoint(pointer.x, pointer.y)
    handleWorldClick(host, wp.x, wp.y)
  })

  host.input.on('pointerupoutside', (pointer: Phaser.Input.Pointer) => {
    releasePointer(pointer.id)
    if (activePointers.size === 0) {
      host.isDragging = false
      host.dragMoved = false
    }
  })

  host.input.on('wheel', (_pointer: Phaser.Input.Pointer, _o: unknown, _dx: number, dy: number) => {
    if (store.bookOpen || store.godDirectorOpen || store.worldIntroOpen || store.dfImportOpen) return
    const factor = dy > 0 ? 0.9 : 1.11
    const dpr = host.getBackingDpr()
    host.targetZoom = Math.max(host.minZoom, Math.min(1.85 * dpr, host.targetZoom * factor))
  })
}

export function updateInteractiveHover(host: TownSceneHost, wp: Phaser.Math.Vector2): void {
  host.hoverGfx.clear()
  // Highlight hovered interactive objects
  for (const obj of host.mapManager.interactiveObjects.values()) {
    if (wp.x >= obj.x && wp.x <= obj.x + obj.width && wp.y >= obj.y && wp.y <= obj.y + obj.height) {
      host.hoverGfx.lineStyle(3, 0xfbbf24, 0.92)
      host.hoverGfx.fillStyle(0xfbbf24, 0.12)
      host.hoverGfx.fillRoundedRect(obj.x, obj.y, obj.width, obj.height, 10)
      host.hoverGfx.strokeRoundedRect(obj.x, obj.y, obj.width, obj.height, 10)
      return
    }
  }
  // Highlight hovered enterable rooms (excluding main_area)
  for (const loc of host.mapManager.locations.values()) {
    if (loc.synthetic) continue
    if (wp.x >= loc.x && wp.x <= loc.x + loc.width && wp.y >= loc.y && wp.y <= loc.y + loc.height) {
      host.hoverGfx.lineStyle(2.5, 0x38bdf8, 0.72)
      host.hoverGfx.strokeRoundedRect(loc.x, loc.y, loc.width, loc.height, 10)
      return
    }
  }
}

export function handleWorldClick(host: TownSceneHost, wx: number, wy: number): void {
  const store = useTownStore()
  const town = store.activeTown
  if (!town) return

  // Check interactive object click
  for (const obj of host.mapManager.interactiveObjects.values()) {
    if (wx >= obj.x && wx <= obj.x + obj.width && wy >= obj.y && wy <= obj.y + obj.height) {
      const meta = (town.interactiveObjects ?? []).find((o) => o.id === obj.objectId)
      store.notify(store.copy.v2.hoveredObjectToast(meta?.name || obj.name, meta?.description || ''))
      if (store.avatarMode && host.playerSprite) {
        const target = host.mapManager.getObjectInteractionPosition(obj.objectId)
        if (target) {
          const path = host.pathfinder.findPath(host.playerSprite.x, host.playerSprite.y, target.x, target.y)
          if (path && path.length > 0) host.playerSprite.setPath(path)
        }
      }
      townSound.click()
      return
    }
  }

  if (!store.avatarMode || !host.playerSprite) return

  const path = host.pathfinder.findPath(host.playerSprite.x, host.playerSprite.y, wx, wy)
  if (path && path.length > 0) {
    host.playerSprite.setPath(path)
    const end = path[path.length - 1]
    const ring = host.add.circle(end.x, end.y, 10, 0x10b981, 0).setStrokeStyle(3, 0x34d399, 0.92).setDepth(800)
    host.tweens.add({
      targets: ring,
      scale: 2.6,
      alpha: 0,
      duration: 400,
      ease: 'Cubic.Out',
      onComplete: () => ring.destroy(),
    })
  }
}

export function updateCamera(host: TownSceneHost, dt: number): void {
  const store = useTownStore()
  const cam = host.cameras.main

  const cmd = store.cameraCommand
  const dpr = host.getBackingDpr()
  if (cmd && cmd.seq !== host.lastCameraCmdSeq) {
    host.lastCameraCmdSeq = cmd.seq
    if (cmd.kind === 'zoom_in') {
      host.targetZoom = Math.min(1.85 * dpr, host.targetZoom * 1.24)
    } else if (cmd.kind === 'zoom_out') {
      host.targetZoom = Math.max(host.minZoom, host.targetZoom * 0.8)
    } else if (cmd.kind === 'reset') {
      host.targetZoom = host.minZoom * 1.02
      cam.centerOn(host.mapW * 0.5, host.mapH * 0.52)
    } else if (cmd.kind === 'focus_npc' && cmd.npcId) {
      host.targetZoom = Math.max(host.targetZoom, Math.min(1.05 * dpr, host.minZoom * 1.48))
    } else if (cmd.kind === 'pan_norm' && typeof cmd.nx === 'number' && typeof cmd.ny === 'number') {
      cam.centerOn(cmd.nx * host.mapW, cmd.ny * host.mapH)
    }
  }

  const nextZoom = Phaser.Math.Linear(cam.zoom, host.targetZoom, Math.min(1, dt * 8.5))
  if (Math.abs(nextZoom - cam.zoom) > 0.0005) {
    cam.setZoom(nextZoom)
  }

  if (!host.isDragging) {
    let followPt: { x: number; y: number } | null = null
    if (store.followedNpcId) {
      const sp = host.npcSprites.get(store.followedNpcId)
      if (sp) followPt = { x: sp.x, y: sp.y - host.metrics.spriteHeight * 0.25 }
    } else if (store.avatarMode && host.playerSprite) {
      followPt = { x: host.playerSprite.x, y: host.playerSprite.y - host.metrics.spriteHeight * 0.2 }
    }
    if (followPt) {
      const curCx = cam.scrollX + cam.width * 0.5
      const curCy = cam.scrollY + cam.height * 0.5
      const rate = Math.min(1, dt * 5.4)
      cam.centerOn(
        Phaser.Math.Linear(curCx, followPt.x, rate),
        Phaser.Math.Linear(curCy, followPt.y, rate),
      )
    }
  }
}

export function syncLayer1PlotOverrides(host: TownSceneHost): void {
  const store = useTownStore()
  const plots = store.activeTown?.buildingPlots ?? []
  for (const plot of plots) {
    const url = (plot.customImageUrl || '').trim()
    if (!url) continue
    const existingUrl = host.plotOverlayUrlMap.get(plot.id)
    if (existingUrl === url && host.plotOverlayMap.has(plot.id)) continue

    const texKey = `plot_tex_${plot.id}_${url.slice(-12).replace(/[^a-zA-Z0-9]/g, '')}`
    const placeImg = () => {
      if (host.destroyed || !host.textures.exists(texKey)) return
      const prev = host.plotOverlayMap.get(plot.id)
      if (prev) prev.destroy()
      const img = host.add.image(plot.x, plot.y, texKey)
      img.setOrigin(0.5, 1)
      const targetW = Math.max(120, plot.width * 1.15)
      const scale = targetW / Math.max(1, img.width)
      img.setScale(scale)
      img.setDepth(plot.y)
      host.plotOverlayMap.set(plot.id, img)
      host.plotOverlayUrlMap.set(plot.id, url)
    }

    if (host.textures.exists(texKey)) {
      placeImg()
    } else {
      host.load.image(texKey, url)
      host.load.once(`filecomplete-image-${texKey}`, placeImg)
      host.load.start()
    }
  }
}
