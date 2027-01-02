<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { CharacterPortrait } from '@/api/types'
import { resolveStandingPortraitUrl, type StandingPortraitRef } from '@/api/modules/standingPortraits'
import PortraitImage from '@/components/PortraitImage.vue'
import { initials } from '@/utils/portraits'

const props = withDefaults(defineProps<{
  standingPortrait?: CharacterPortrait | StandingPortraitRef | null
  portrait?: CharacterPortrait | null
  gameKey?: string
  name?: string
  size?: number
}>(), { standingPortrait: null, portrait: null, gameKey: '', name: '', size: 36 })

const standingUrl = ref('')
const standingFailed = ref(false)
let loadVersion = 0

const standingRef = computed<StandingPortraitRef | null>(() => {
  const sp = props.standingPortrait
  return sp && sp.kind === 'upload' && sp.asset_id ? { kind: 'upload', asset_id: sp.asset_id } : null
})
const hasStandingImage = computed(() => Boolean(standingRef.value && standingUrl.value && !standingFailed.value))
const hasExplicitPortrait = computed(() => {
  const p = props.portrait
  if (!p?.kind) return false
  if (p.kind === 'upload' || p.kind === 'generated') return Boolean(p.asset_id)
  if (p.kind === 'plugin') return Boolean(p.plugin_id && p.path)
  return p.kind === 'builtin' && Boolean(p.id && /^\w+:\d+$/.test(p.id))
})
const boxStyle = computed(() => ({ width: `${props.size}px`, height: `${props.size}px` }))
const initialFontStyle = computed(() => ({ fontSize: `${Math.max(11, Math.round(props.size * 0.38))}px` }))

watch(
  () => standingRef.value?.asset_id || '',
  async (assetId) => {
    const version = ++loadVersion
    standingUrl.value = ''
    standingFailed.value = false
    if (!assetId) return
    try {
      const url = await resolveStandingPortraitUrl({ kind: 'upload', asset_id: assetId })
      if (version === loadVersion) standingUrl.value = url
    } catch {
      if (version === loadVersion) standingFailed.value = true
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => { loadVersion += 1 })
</script>

<template>
  <span
    v-if="hasStandingImage"
    class="relative inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full border border-[var(--border-subtle)] bg-gradient-to-br from-[var(--accent-soft)]/50 to-[var(--bg-surface-2)] select-none"
    :style="boxStyle"
    :title="name"
    role="img"
    :aria-label="name || 'avatar'"
    data-testid="phone-avatar-standing"
  >
    <img :src="standingUrl" alt="" class="absolute inset-0 h-full w-full object-cover object-top scale-[1.85] origin-top" @error="standingFailed = true">
  </span>
  <PortraitImage
    v-else-if="hasExplicitPortrait"
    :portrait="portrait"
    :game-key="gameKey"
    :name="name"
    :size="size"
    data-testid="phone-avatar-portrait"
  />
  <span
    v-else
    class="relative inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full border border-[var(--accent-border)]/60 bg-gradient-to-br from-[var(--accent-soft)] to-[var(--bg-surface-2)] font-semibold text-[var(--accent-strong)] select-none"
    :style="boxStyle"
    :title="name"
    role="img"
    :aria-label="name || 'avatar'"
    data-testid="phone-avatar-monogram"
  >
    <span class="df-display leading-none" :style="initialFontStyle">{{ initials(name) }}</span>
  </span>
</template>
