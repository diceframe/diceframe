<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { CharacterPortrait } from '@/api/types'
import { apiBlob } from '@/api/client'
import { builtinPortraits, initials, resolveBuiltinPortrait } from '@/utils/portraits'

const props = withDefaults(defineProps<{
  portrait?: CharacterPortrait | null
  ruleId?: string
  seed?: string
  name?: string
  size?: number
}>(), { size: 48 })

const uploadUrl = ref('')
const uploadFailed = ref(false)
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
const boxStyle = computed(() => ({ width: `${props.size}px`, height: `${props.size}px` }))
const builtinStyle = computed(() => ({
  backgroundImage: `url("${builtin.value.image}")`,
  backgroundPosition: builtin.value.position,
  backgroundSize: 'cover',
}))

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
    class="inline-flex items-center justify-center rounded-full overflow-hidden border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] shrink-0 select-none"
    :style="boxStyle"
    :title="name"
    role="img"
    :aria-label="name || 'avatar'"
  >
    <img v-if="hasImage && uploadUrl" :src="uploadUrl" alt="" class="w-full h-full object-cover" @error="uploadFailed = true">
    <span v-else-if="hasValidBuiltin || builtin.image" class="w-full h-full block" :style="builtinStyle" />
    <span v-else class="text-xs font-bold text-[var(--accent-strong)]">{{ initials(name) }}</span>
  </span>
</template>
