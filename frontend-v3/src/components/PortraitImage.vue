<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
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
}>(), { size: 48, fallbackMode: 'builtin' })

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
const silhouetteGender = computed(() => inferSilhouetteGender(props.name, props.gender, props.seed || props.name))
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
    <!-- Default Male/Female Bust Silhouette for Unassigned NPCs -->
    <svg
      v-if="useSilhouette"
      viewBox="0 0 64 64"
      class="w-full h-full"
      aria-hidden="true"
      :data-testid="`portrait-silhouette-${silhouetteGender}`"
    >
      <defs>
        <linearGradient :id="`sil-bg-${silhouetteGender}`" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" :stop-color="silhouetteGender === 'female' ? '#4a3552' : '#2d3b4e'" stop-opacity="0.92" />
          <stop offset="100%" :stop-color="silhouetteGender === 'female' ? '#251c2e' : '#18212e'" stop-opacity="0.98" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" :fill="`url(#sil-bg-${silhouetteGender})`" />
      <g v-if="silhouetteGender === 'female'" fill="currentColor" class="text-[var(--accent-strong)]/80">
        <!-- Graceful female bust silhouette with shoulder-length hair -->
        <path d="M32 12c-8.5 0-14 6.2-14 14.5 0 4.5 1.2 8.7 2.8 11.4 1.3-1.4 3-2.5 5-3.2-.8-1.8-1.3-3.9-1.3-6.2 0-5.4 3.4-9.5 7.5-9.5s7.5 4.1 7.5 9.5c0 2.3-.5 4.4-1.3 6.2 2 .7 3.7 1.8 5 3.2 1.6-2.7 2.8-6.9 2.8-11.4C46 18.2 40.5 12 32 12z" opacity="0.55" />
        <circle cx="32" cy="25" r="9.2" />
        <path d="M13 58c1.6-10.2 8.6-16.8 19-16.8s17.4 6.6 19 16.8z" />
      </g>
      <g v-else fill="currentColor" class="text-[var(--accent-strong)]/80">
        <!-- Classic male broad-shoulder bust silhouette -->
        <circle cx="32" cy="24" r="9.8" />
        <path d="M10.5 58c1.4-11.2 9.4-18 21.5-18s20.1 6.8 21.5 18z" />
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
