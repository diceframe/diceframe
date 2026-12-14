<script setup lang="ts">
import { computed } from 'vue'
import qrcode from 'qrcode-generator'

const props = withDefaults(defineProps<{
  value: string
  size?: number
  level?: 'L' | 'M' | 'Q' | 'H'
}>(), { size: 196, level: 'M' })

const QUIET_ZONE = 4

function utf8StringToBytes(factory: typeof qrcode): (text: string) => number[] {
  const fromPkg = (factory as unknown as { stringToBytesFuncs?: Record<string, (t: string) => number[]> }).stringToBytesFuncs?.['UTF-8']
  if (typeof fromPkg === 'function') return fromPkg
  return (text: string) => Array.from(new TextEncoder().encode(text))
}

const model = computed(() => {
  if (!props.value) return null
  qrcode.stringToBytes = utf8StringToBytes(qrcode)
  const qr = qrcode(0, props.level)
  qr.addData(props.value)
  qr.make()
  const count = qr.getModuleCount()
  const parts: string[] = []
  for (let row = 0; row < count; row++) {
    for (let col = 0; col < count; col++) {
      if (qr.isDark(row, col)) parts.push(`M${col + QUIET_ZONE} ${row + QUIET_ZONE}h1v1h-1z`)
    }
  }
  return { extent: count + QUIET_ZONE * 2, path: parts.join('') }
})
</script>

<template>
  <svg
    v-if="model"
    :width="size"
    :height="size"
    :viewBox="`0 0 ${model.extent} ${model.extent}`"
    class="block rounded-xl shadow-md"
    role="img"
    shape-rendering="crispEdges"
  >
    <rect :width="model.extent" :height="model.extent" fill="#ffffff" />
    <path :d="model.path" fill="#000000" />
  </svg>
</template>
