<script setup lang="ts">
import { computed, onBeforeUnmount, ref, useId, watch } from 'vue'
import type { CharacterPortrait } from '@/api/types'
import { apiBlob } from '@/api/client'
import { builtinPortraits, inferSilhouetteGender, initials, resolveBuiltinPortrait } from '@/utils/portraits'

const props = withDefaults(defineProps<{
  portrait?: CharacterPortrait | null
  ruleId?: string
  seed?: string
  name?: string
  size?: number
  fallbackMode?: 'builtin' | 'silhouette'
  gender?: string
  contextText?: string
}>(), { size: 48, fallbackMode: 'builtin' })

const svgUid = useId()

const uploadUrl = ref('')
const uploadFailed = ref(false)
const builtinFailed = ref(false)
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
const silhouetteGender = computed(() => inferSilhouetteGender(props.name, props.gender, props.contextText))
const showBuiltinImg = computed(() => !hasImage.value && !useSilhouette.value && (hasValidBuiltin.value || Boolean(builtin.value.image)) && !builtinFailed.value)
const boxStyle = computed(() => ({ width: `${props.size}px`, height: `${props.size}px` }))
const initialFontStyle = computed(() => ({
  fontSize: `${Math.max(11, Math.round(props.size * 0.36))}px`,
}))
const builtinImgStyle = computed(() => ({
  objectPosition: builtin.value.position,
}))

watch(() => builtin.value.image, () => {
  builtinFailed.value = false
})

watch(
  () => {
    const p = props.portrait
    if (p?.kind === 'plugin') return `plugin:${p.plugin_id || ''}:${p.path || ''}`
    return ['upload', 'generated'].includes(String(p?.kind || '')) ? `${p?.kind}:${p?.asset_id || ''}` : ''
  },
  async (key) => {
    const version = ++loadVersion
    clearUploadUrl()
    uploadFailed.value = false
    const p = props.portrait
    if (!key || !p) return
    let nextUrl = ''
    try {
      let path = ''
      if (p.kind === 'plugin' && p.plugin_id && p.path) {
        const clean = p.path.split('/').filter(Boolean).map(encodeURIComponent).join('/')
        path = `/plugins/assets/${encodeURIComponent(p.plugin_id)}/${clean}`
      } else if (p.kind === 'generated' && p.asset_id) {
        path = `/generated-images/${encodeURIComponent(p.asset_id)}`
      } else if (p.kind === 'upload' && p.asset_id) {
        path = `/avatars/${encodeURIComponent(p.asset_id)}`
      } else {
        return
      }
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
    role="img"
    :aria-label="name || 'avatar'"
  >
    <!-- Distinct Male / Female / Neutral Hooded Bust Silhouette for Unassigned NPCs -->
    <svg
      v-if="useSilhouette"
      viewBox="0 0 64 64"
      class="w-full h-full"
      aria-hidden="true"
      :data-testid="`portrait-silhouette-${silhouetteGender}`"
    >
      <defs>
        <linearGradient :id="`sil-bg-${svgUid}`" x1="0" y1="0" x2="1" y2="1">
          <stop
            offset="0%"
            :stop-color="silhouetteGender === 'female' ? '#51375b' : silhouetteGender === 'male' ? '#2c4159' : '#3e352b'"
            stop-opacity="0.94"
          />
          <stop
            offset="100%"
            :stop-color="silhouetteGender === 'female' ? '#24182c' : silhouetteGender === 'male' ? '#152130' : '#1b1713'"
            stop-opacity="0.98"
          />
        </linearGradient>
      </defs>
      <rect width="64" height="64" :fill="`url(#sil-bg-${svgUid})`" />
      <g v-if="silhouetteGender === 'female'" fill="currentColor" class="text-[var(--accent-strong)]/85">
        <!-- Sculpted female silhouette: flowing hair waves, slender neck, tapered collar -->
        <path d="M32 10c-9.2 0-15.2 6.6-15.2 15.8 0 6.2 1.8 11.4 4.2 14.5 1.8-1.4 3.8-2.4 6-3-.9-2.2-1.4-4.7-1.4-7.4 0-5.2 2.8-9.1 6.4-9.1s6.4 3.9 6.4 9.1c0 2.7-.5 5.2-1.4 7.4 2.2.6 4.2 1.6 6 3 2.4-3.1 4.2-8.3 4.2-14.5C47.2 16.6 41.2 10 32 10z" opacity="0.62" />
        <ellipse cx="32" cy="25.5" rx="7.6" ry="8.8" />
        <path d="M28.5 33h7v5.5h-7z" />
        <path d="M14.5 59c1.5-10.2 8-16.5 17.5-16.5S48 48.8 49.5 59z" />
      </g>
      <g v-else-if="silhouetteGender === 'male'" fill="currentColor" class="text-[var(--accent-strong)]/85">
        <!-- Sculpted male silhouette: short swept hair, strong jaw/neck, collared broad shoulders -->
        <path d="M22.5 21.5c.4-6.2 4.6-10 10.2-10 4.5 0 7.7 2.2 9 5.5.8 1.9.7 4.2.2 6.2-1.3-2.6-3.4-4-6.4-4.4-4.8-.6-9.5.4-13 2.7z" opacity="0.72" />
        <path d="M24 23.5c0-4.8 3.6-8.2 8-8.2s8 3.4 8 8.2c0 5.4-3.1 10-8 10s-8-4.6-8-10z" />
        <path d="M27.5 32.5h9v6h-9z" />
        <path d="M9.5 59c1.2-11.2 8.4-18.2 18.2-19.6l4.3 5.4 4.3-5.4C46.1 40.8 53.3 47.8 54.5 59z" />
      </g>
      <g v-else fill="currentColor" class="text-[var(--accent-strong)]/78">
        <!-- Neutral hooded traveler cloak silhouette when gender is genuinely unspecified -->
        <path d="M32 11c-8.8 0-15 6.8-15.6 15.8L14 40.5c-2.2 4.6-3.5 10.7-4 18.5h44c-.5-7.8-1.8-13.9-4-18.5l-2.4-13.7C47 17.8 40.8 11 32 11zm0 8.5c4.3 0 7.5 3.6 7.5 8.5s-3.2 8.8-7.5 8.8-7.5-3.9-7.5-8.8 3.2-8.5 7.5-8.5z" />
      </g>
    </svg>
    <!-- Always-present initials badge underneath so loading or broken images never show an empty black ring -->
    <span
      v-else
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
      v-else-if="showBuiltinImg"
      :src="builtin.image"
      alt=""
      class="absolute inset-0 w-full h-full object-cover"
      :style="builtinImgStyle"
      @error="builtinFailed = true"
    >
  </span>
</template>
