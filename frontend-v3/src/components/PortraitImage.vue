<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { CharacterPortrait } from '@/api/types'
import { apiBlob, getCurrentGameKey } from '@/api/client'
import { gamePortraitAssetPath } from '@/api/sceneImages'
import { builtinPortraits, hostileSurfaceStyle, inferSilhouetteGender, initials, monogramSurfaceStyle, resolveBuiltinPortrait, silhouettePortraitUrl } from '@/utils/portraits'

const props = withDefaults(defineProps<{
  portrait?: CharacterPortrait | null
  ruleId?: string
  seed?: string
  name?: string
  size?: number
  gameKey?: string
  fallbackMode?: 'builtin' | 'silhouette' | 'monogram' | 'hostile'
  gender?: string
  contextText?: string
}>(), { size: 48, fallbackMode: 'builtin', gameKey: '' })

const uploadUrl = ref('')
const uploadFailed = ref(false)
const builtinFailed = ref(false)
const silhouetteFailed = ref(false)
let ownsUploadUrl = false
let loadVersion = 0

function clearUploadUrl() {
  if (ownsUploadUrl && uploadUrl.value.startsWith('blob:')) URL.revokeObjectURL(uploadUrl.value)
  uploadUrl.value = ''
  ownsUploadUrl = false
}

const hasValidBuiltin = computed(() => {
  const portrait = props.portrait
  if (!portrait || portrait.kind !== 'builtin') return false
  const [storedRule, rawIndex] = String(portrait.id || '').split(':')
  const options = builtinPortraits(storedRule)
  const index = Number(rawIndex)
  return Number.isInteger(index) && index >= 0 && index < options.length
})

const builtin = computed(() => resolveBuiltinPortrait(props.portrait, props.ruleId, props.seed || props.name))
const isUpload = computed(() => props.portrait?.kind === 'upload' && !!props.portrait.asset_id && !uploadFailed.value)
const isGenerated = computed(() => props.portrait?.kind === 'generated' && !!props.portrait.asset_id && !uploadFailed.value)
const isPlugin = computed(() => props.portrait?.kind === 'plugin' && !!props.portrait.plugin_id && !!props.portrait.path && !uploadFailed.value)
const hasImage = computed(() => isUpload.value || isGenerated.value || isPlugin.value)
const useSilhouette = computed(() => props.fallbackMode === 'silhouette' && !hasImage.value && !hasValidBuiltin.value)
const useMonogram = computed(() => props.fallbackMode === 'monogram' && !hasImage.value && !hasValidBuiltin.value)
const useHostile = computed(() => props.fallbackMode === 'hostile' && !hasImage.value && !hasValidBuiltin.value)
const silhouetteGender = computed(() => inferSilhouetteGender(props.name, props.gender, props.contextText))
const silhouetteImageUrl = computed(() => silhouettePortraitUrl(silhouetteGender.value))
const showSilhouetteImg = computed(() => useSilhouette.value && !silhouetteFailed.value)
const showBuiltinImg = computed(() => !hasImage.value && !useSilhouette.value && !useMonogram.value && !useHostile.value && (hasValidBuiltin.value || Boolean(builtin.value.image)) && !builtinFailed.value)
const fallbackSurface = computed(() => {
  if (useHostile.value) return hostileSurfaceStyle()
  if (useMonogram.value) return monogramSurfaceStyle(props.seed || props.name)
  return null
})
const boxStyle = computed(() => ({
  width: `${props.size}px`,
  height: `${props.size}px`,
  ...(fallbackSurface.value ? { background: fallbackSurface.value.background, borderColor: fallbackSurface.value.borderColor } : {}),
}))
const initialFontStyle = computed(() => ({
  fontSize: `${Math.max(11, Math.round(props.size * (useMonogram.value || useHostile.value ? 0.42 : 0.36)))}px`,
  ...(fallbackSurface.value ? { color: fallbackSurface.value.color } : {}),
}))
const builtinImgStyle = computed(() => ({
  objectPosition: builtin.value.position,
}))

watch(() => builtin.value.image, () => {
  builtinFailed.value = false
})

watch(silhouetteImageUrl, () => {
  silhouetteFailed.value = false
})

watch(
  () => {
    const p = props.portrait
    const effectiveGameKey = props.gameKey || getCurrentGameKey()
    if (p?.kind === 'plugin') return `${effectiveGameKey}:plugin:${p.plugin_id || ''}:${p.path || ''}`
    return ['upload', 'generated'].includes(String(p?.kind || '')) ? `${effectiveGameKey}:${p?.kind}:${p?.asset_id || ''}` : ''
  },
  async (key) => {
    const version = ++loadVersion
    clearUploadUrl()
    uploadFailed.value = false
    const p = props.portrait
    if (!key || !p) return
    let nextUrl = ''
    try {
      const path = gamePortraitAssetPath(props.gameKey || getCurrentGameKey(), p)
      if (!path) return
      const res = await apiBlob(path)
      nextUrl = URL.createObjectURL(await res.blob())
      if (version !== loadVersion) {
        URL.revokeObjectURL(nextUrl)
        return
      }
      uploadUrl.value = nextUrl
      ownsUploadUrl = true
    } catch {
      if (nextUrl) URL.revokeObjectURL(nextUrl)
      if (version === loadVersion) uploadFailed.value = true
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  loadVersion += 1
  clearUploadUrl()
})
</script>

<template>
  <span
    class="relative inline-flex items-center justify-center rounded-full overflow-hidden border border-[var(--border-subtle)] bg-gradient-to-br from-[var(--bg-surface-3)] to-[var(--bg-surface-2)] shrink-0 select-none"
    :style="boxStyle"
    :title="name"
    :data-fallback-mode="useHostile ? 'hostile' : useMonogram ? 'monogram' : undefined"
    role="img"
    :aria-label="name || 'avatar'"
  >
    <!-- Always-present initials badge underneath so loading or broken images never show an empty black ring -->
    <span
      class="df-display font-bold leading-none text-[var(--accent-strong)]"
      :style="initialFontStyle"
      data-testid="portrait-initials"
    >
      {{ initials(name) }}
    </span>
    <img
      v-if="hasImage && uploadUrl"
      :src="uploadUrl"
      alt=""
      class="absolute inset-0 w-full h-full object-cover"
      @error="uploadFailed = true"
    >
    <img
      v-else-if="showSilhouetteImg"
      :src="silhouetteImageUrl"
      alt=""
      class="absolute inset-0 w-full h-full object-cover"
      :data-testid="`portrait-silhouette-${silhouetteGender}`"
      @error="silhouetteFailed = true"
    >
    <img
      v-else-if="showBuiltinImg"
      :src="builtin.image"
      alt=""
      class="absolute inset-0 w-full h-full object-cover"
      :style="builtinImgStyle"
      @error="builtinFailed = true"
    >
  </span>
</template>
