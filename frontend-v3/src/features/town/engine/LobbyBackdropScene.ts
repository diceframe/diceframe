import Phaser from 'phaser'

const LOBBY_MAP_W = 2752
const LOBBY_MAP_H = 1536
const LOBBY_BG_URL = '/shared-assets/town-assets/worlds/qingyun/background.webp'

/**
 * Full-bleed living world artwork behind the lobby selector.
 * Displays the original 2752x1536 Qingyun Ferry painting with gentle cinematic pan.
 */
export class LobbyBackdropScene extends Phaser.Scene {
  private panClock = 0
  private destroyed = false
  private mapImage!: Phaser.GameObjects.Image
  private duskOverlay!: Phaser.GameObjects.Rectangle

  constructor() {
    super('LobbyBackdropScene')
  }

  private fitCameraToViewport() {
    const cam = this.cameras.main
    const viewW = Math.max(320, this.scale.width)
    const viewH = Math.max(240, this.scale.height)
    const zoom = Math.max(viewW / (LOBBY_MAP_W * 0.88), viewH / (LOBBY_MAP_H * 0.88), 0.55)
    cam.setZoom(zoom)
    cam.setBounds(0, 0, LOBBY_MAP_W, LOBBY_MAP_H)
    if (this.duskOverlay) {
      this.duskOverlay.setPosition(viewW / 2, viewH / 2)
      this.duskOverlay.setSize(viewW + 80, viewH + 80)
    }
  }

  create() {
    this.destroyed = false
    this.events.once(Phaser.Scenes.Events.SHUTDOWN, () => {
      this.destroyed = true
    })
    this.events.once(Phaser.Scenes.Events.DESTROY, () => {
      this.destroyed = true
    })
    this.cameras.main.setBackgroundColor('#0c1220')

    const mapKey = 'lobby:qingyun:bg'
    const mount = () => {
      if (this.destroyed || !this.textures.exists(mapKey)) return
      this.textures.get(mapKey).setFilter(Phaser.Textures.FilterMode.LINEAR)
      if (this.mapImage) this.mapImage.destroy()
      this.mapImage = this.add.image(LOBBY_MAP_W / 2, LOBBY_MAP_H / 2, mapKey).setDisplaySize(LOBBY_MAP_W, LOBBY_MAP_H).setDepth(1)
    }

    if (this.textures.exists(mapKey)) {
      mount()
    } else {
      this.load.image(mapKey, LOBBY_BG_URL)
      this.load.once('complete', mount)
      this.load.start()
    }

    this.duskOverlay = this.add
      .rectangle(this.scale.width / 2, this.scale.height / 2, this.scale.width + 80, this.scale.height + 80, 0x090f1e, 0.38)
      .setScrollFactor(0)
      .setDepth(10)

    this.fitCameraToViewport()
    this.scale.on('resize', () => this.fitCameraToViewport())
  }

  update(_time: number, deltaMs: number) {
    const dt = Math.min(deltaMs, 50) / 1000
    this.panClock += dt
    const cam = this.cameras.main
    const visibleW = cam.width / cam.zoom
    const visibleH = cam.height / cam.zoom
    const maxPanX = Math.max(0, (LOBBY_MAP_W - visibleW) * 0.42)
    const maxPanY = Math.max(0, (LOBBY_MAP_H - visibleH) * 0.42)

    cam.centerOn(
      LOBBY_MAP_W * 0.5 + Math.sin(this.panClock * 0.12) * maxPanX,
      LOBBY_MAP_H * 0.5 + Math.cos(this.panClock * 0.09) * maxPanY,
    )
  }
}
