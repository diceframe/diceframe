<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import Phaser from 'phaser'
import { LobbyBackdropScene } from './LobbyBackdropScene'
import { TownScene } from './TownScene'

const props = defineProps<{
  mode: 'play' | 'lobby'
}>()

const containerRef = ref<HTMLElement | null>(null)
let gameInstance: Phaser.Game | null = null
let resizeObserver: ResizeObserver | null = null

onMounted(() => {
  if (!containerRef.value) return
  const hostEl = containerRef.value
  const dpr = Math.min(Math.max(window.devicePixelRatio || 1, 1), 2)
  const SceneClass = props.mode === 'play' ? TownScene : LobbyBackdropScene
  const initW = Math.max(320, Math.round((hostEl.clientWidth || window.innerWidth) * dpr))
  const initH = Math.max(240, Math.round((hostEl.clientHeight || window.innerHeight) * dpr))

  gameInstance = new Phaser.Game({
    type: Phaser.AUTO,
    parent: hostEl,
    width: initW,
    height: initH,
    backgroundColor: '#25392c',
    pixelArt: false,
    antialias: true,
    input: {
      activePointers: 3,
    },
    scale: {
      mode: Phaser.Scale.NONE,
    },
    scene: [SceneClass],
  })

  const syncCanvasCss = () => {
    const canvas = gameInstance?.canvas
    if (!canvas) return
    canvas.style.width = '100%'
    canvas.style.height = '100%'
    canvas.style.display = 'block'
  }
  syncCanvasCss()

  resizeObserver = new ResizeObserver(() => {
    if (!gameInstance || !containerRef.value) return
    const curDpr = Math.min(Math.max(window.devicePixelRatio || 1, 1), 2)
    const nextW = Math.max(320, Math.round(containerRef.value.clientWidth * curDpr))
    const nextH = Math.max(240, Math.round(containerRef.value.clientHeight * curDpr))
    if (gameInstance.scale.width !== nextW || gameInstance.scale.height !== nextH) {
      gameInstance.scale.resize(nextW, nextH)
    }
    syncCanvasCss()
  })
  resizeObserver.observe(hostEl)
})

onBeforeUnmount(() => {
  if (resizeObserver) {
    resizeObserver.disconnect()
    resizeObserver = null
  }
  if (gameInstance) {
    gameInstance.destroy(true)
    gameInstance = null
  }
})
</script>

<template>
  <div ref="containerRef" class="town-phaser-host" />
</template>

<style scoped>
.town-phaser-host {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  overflow: hidden;
  touch-action: none;
}
</style>
