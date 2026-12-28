<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Download, Lock, Maximize2, Pause, Play, RotateCw, Star, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import {
  DialogContent,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
  VisuallyHidden,
} from 'reka-ui'
import {
  buildBadgeBackSvg,
  buildBadgeFrontSvg,
  buildBadgeMaskDataUrl,
  exportHonorCardPng,
  resolveLocalizedText,
  type HonorsActiveCredential,
  type HonorsBadgeDefinition,
} from './badgeArtwork'
import { downloadBlob } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  open: boolean
  badge: HonorsBadgeDefinition | null
  active: HonorsActiveCredential | null
  owned: boolean
  isFeatured: boolean
  featuredBusy?: boolean
}>()

const emit = defineEmits<{
  close: []
  'set-featured': [badgeId: string]
}>()

const { locale, t } = useAppLocale()
const toast = useToastStore()

const isFlipped = ref(false)
const isFlipping = ref(false)
const autoSpin = ref(false)
const tiltX = ref(0)
const tiltY = ref(0)
const lightX = ref(30)
const lightY = ref(24)
const exportBusy = ref(false)

// Fullscreen Magnifier Loupe
const zoomOpen = ref(false)
const zoomScale = ref<1 | 1.5 | 2>(1)
const panX = ref(0)
const panY = ref(0)
const dragging = ref(false)
const dragStart = ref({ x: 0, y: 0 })
const dragMoved = ref(false)
let flipTimer: number | null = null

const title = computed(() => (props.badge ? resolveLocalizedText(props.badge.name, locale.value, props.badge.id) : ''))
const subtitle = computed(() => (props.badge ? resolveLocalizedText(props.badge.subtitle, locale.value, '') : ''))
const description = computed(() => (props.badge ? resolveLocalizedText(props.badge.description, locale.value, '') : ''))
const obtainHint = computed(() => (props.badge ? resolveLocalizedText(props.badge.obtain_hint, locale.value, '') : ''))
const craft = computed(() => (props.badge ? resolveLocalizedText(props.badge.craft, locale.value, '') : ''))

const badgeEditionNo = computed(() => {
  if (!props.badge || !props.owned) return 0
  return Number(props.active?.editions?.[props.badge.id] || 0)
})
const holderName = computed(() => (props.owned && props.active?.name ? props.active.name : t('honorsPreviewHolder')))
const holderId = computed(() => {
  if (!props.owned || !props.active?.id) return 'DF-PREVIEW'
  return badgeEditionNo.value > 0
    ? `#${String(badgeEditionNo.value).padStart(4, '0')} · ${props.active.id}`
    : props.active.id
})
const issuedDate = computed(() => {
  const ts = props.active?.iat
  if (!ts) return '2026'
  const d = new Date(ts * 1000)
  return `${d.getFullYear()}.${String(d.getMonth() + 1).padStart(2, '0')}.${String(d.getDate()).padStart(2, '0')}`
})

const uid = computed(() => `insp-${(props.badge?.id || 'x').replace(/[^a-z0-9]/gi, '')}`)
const frontSvg = computed(() => (props.badge ? buildBadgeFrontSvg(props.badge, locale.value, uid.value, false) : ''))
const backSvg = computed(() =>
  props.badge
    ? buildBadgeBackSvg(props.badge, {
        holderName: holderName.value,
        holderId: holderId.value,
        issuedLabel: props.owned ? `ISSUED · ${issuedDate.value}` : 'PREVIEW · SAMPLE',
        awardedPrefix: t('honorsAwardedTo'),
        uid: `${uid.value}-b`,
      })
    : '',
)
const maskImage = computed(() => (props.badge ? buildBadgeMaskDataUrl(props.badge) : 'none'))

const ornamentStyle = computed(() => {
  if (autoSpin.value) return {}
  const baseY = isFlipped.value ? 180 : 0
  return { transform: `rotateX(${tiltX.value}deg) rotateY(${baseY + tiltY.value}deg)` }
})

const sheenStyle = computed(() => ({
  WebkitMaskImage: maskImage.value,
  maskImage: maskImage.value,
  WebkitMaskSize: '100% 100%',
  maskSize: '100% 100%',
  WebkitMaskRepeat: 'no-repeat',
  maskRepeat: 'no-repeat',
  background: `radial-gradient(circle at ${lightX.value}% ${lightY.value}%, rgba(255,250,232,0.82) 0%, rgba(255,238,196,0.22) 34%, rgba(0,0,0,0.34) 78%)`,
}))

const specularStyle = computed(() => {
  const angle = Math.atan2(lightY.value - 50, lightX.value - 50) * (180 / Math.PI) + 90
  return {
    WebkitMaskImage: maskImage.value,
    maskImage: maskImage.value,
    WebkitMaskSize: '100% 100%',
    maskSize: '100% 100%',
    WebkitMaskRepeat: 'no-repeat',
    maskRepeat: 'no-repeat',
    background: `linear-gradient(${angle}deg, transparent 22%, rgba(255,252,240,0.74) 48%, rgba(255,252,240,0.14) 56%, transparent 78%)`,
  }
})

function onPointerMove(e: PointerEvent) {
  if (autoSpin.value) return
  const target = e.currentTarget as HTMLElement | null
  if (!target) return
  const rect = target.getBoundingClientRect()
  const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
  const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height))
  tiltY.value = (nx - 0.5) * 32
  tiltX.value = -(ny - 0.5) * 32
  lightX.value = Number((nx * 100).toFixed(1))
  lightY.value = Number((ny * 100).toFixed(1))
}

function resetLighting() {
  tiltX.value = 0
  tiltY.value = 0
  lightX.value = 30
  lightY.value = 24
}

function toggleFlip() {
  autoSpin.value = false
  isFlipped.value = !isFlipped.value
  isFlipping.value = true
  resetLighting()
  if (flipTimer) window.clearTimeout(flipTimer)
  flipTimer = window.setTimeout(() => { isFlipping.value = false }, 680)
}

function openZoom() {
  zoomScale.value = 1
  panX.value = 0
  panY.value = 0
  zoomOpen.value = true
}

function setZoomScale(next: 1 | 1.5 | 2) {
  zoomScale.value = next
  if (next === 1) { panX.value = 0; panY.value = 0 }
}

function onZoomDown(e: PointerEvent) {
  dragMoved.value = false
  if (zoomScale.value <= 1) return
  dragging.value = true
  dragStart.value = { x: e.clientX - panX.value, y: e.clientY - panY.value }
}

function onZoomMove(e: PointerEvent) {
  onPointerMove(e)
  if (!dragging.value || zoomScale.value <= 1) return
  const nx = e.clientX - dragStart.value.x
  const ny = e.clientY - dragStart.value.y
  if (Math.abs(nx - panX.value) > 2 || Math.abs(ny - panY.value) > 2) dragMoved.value = true
  const bound = zoomScale.value === 2 ? 190 : 110
  panX.value = Math.max(-bound, Math.min(bound, nx))
  panY.value = Math.max(-bound, Math.min(bound, ny))
}

function onZoomClick() {
  if (dragMoved.value) { dragMoved.value = false; return }
  toggleFlip()
}

async function downloadCard() {
  if (!props.badge || !props.active || !props.owned) return
  exportBusy.value = true
  try {
    const blob = await exportHonorCardPng({
      badge: props.badge,
      locale: locale.value,
      holderName: props.active.name,
      holderId: holderId.value,
      issuedDate: issuedDate.value,
      awardedPrefix: t('honorsAwardedTo'),
    })
    downloadBlob(blob, `diceframe-honor-${props.badge.id}-${props.active.id}.png`)
    toast.success(t('honorsExportDone'))
  } catch {
    toast.error(t('honorsExportFailed'))
  } finally {
    exportBusy.value = false
  }
}

function onZoomOpenChange(next: boolean) {
  if (!next) zoomOpen.value = false
}

watch(() => props.open, (v) => {
  if (v) {
    isFlipped.value = false
    autoSpin.value = false
    zoomOpen.value = false
    resetLighting()
  }
})
onBeforeUnmount(() => {
  if (flipTimer) window.clearTimeout(flipTimer)
})
</script>

<template>
  <DfModal :open="open && Boolean(badge)" :title="title" :subtitle="subtitle" size="lg" @close="emit('close')">
    <div v-if="badge" class="grid grid-cols-1 md:grid-cols-[260px_minmax(0,1fr)] gap-6 items-center">
      <!-- 3D Velvet Pedestal Stage -->
      <div
        class="df-stage relative rounded-2xl border border-[var(--accent-border)]/45 p-5 flex flex-col items-center justify-center min-h-[296px] select-none cursor-pointer overflow-hidden"
        role="button"
        tabindex="0"
        @pointermove="onPointerMove"
        @pointerleave="resetLighting"
        @click="toggleFlip"
        @keydown.enter.prevent="toggleFlip"
      >
        <div class="df-stage-glow pointer-events-none" />
        <button
          type="button"
          class="absolute top-2.5 right-2.5 z-20 h-7 w-7 rounded-lg bg-black/45 border border-white/15 text-slate-200 hover:text-[var(--accent-strong)] grid place-items-center cursor-pointer"
          :title="t('honorsZoomIn')"
          @click.stop="openZoom"
        >
          <Maximize2 class="h-3.5 w-3.5" />
        </button>

        <div
          class="df-ornament"
          :class="{ 'is-flipping': isFlipping, 'is-spinning': autoSpin, 'is-locked': !owned }"
          :style="ornamentStyle"
        >
          <div class="df-face df-front">
            <img v-if="badge.image_url" :src="badge.image_url" :alt="title" class="w-full h-full object-contain drop-shadow-2xl" draggable="false" />
            <div v-else class="w-full h-full" v-html="frontSvg" />
            <div class="df-sheen" :style="sheenStyle" />
            <div class="df-specular" :style="specularStyle" />
          </div>
          <div class="df-face df-back">
            <div class="w-full h-full" v-html="backSvg" />
            <div class="df-sheen" :style="sheenStyle" />
            <div class="df-specular" :style="specularStyle" />
          </div>
        </div>

        <div class="df-pedestal-shadow pointer-events-none" />
        <p class="mt-3 text-[11px] text-slate-300/85 relative z-10 text-center">
          {{ isFlipped ? t('honorsStageBackHint') : t('honorsStageFrontHint') }}
        </p>
      </div>

      <!-- Details & Museum Controls -->
      <div class="space-y-4">
        <div class="flex flex-wrap items-center gap-2">
          <span
            class="px-2.5 py-0.5 rounded-full text-[11px] font-semibold inline-flex items-center gap-1"
            :class="owned ? 'bg-[var(--success-soft)] text-[var(--success)]' : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
          >
            <Lock v-if="!owned" class="h-3 w-3" />
            <span>{{ owned ? t('honorsBadgeOwned') : t('honorsBadgeLocked') }}</span>
          </span>
          <span v-if="badgeEditionNo > 0" class="px-2.5 py-0.5 rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] font-mono text-[11px] text-[var(--accent-strong)]">
            NO. {{ String(badgeEditionNo).padStart(4, '0') }}
          </span>
        </div>

        <p v-if="description" class="text-xs text-[var(--text-secondary)] leading-relaxed">{{ description }}</p>

        <dl class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 divide-y divide-[var(--border-subtle)] text-xs">
          <div v-if="obtainHint" class="px-3.5 py-2.5 space-y-0.5">
            <dt class="text-[10.5px] uppercase tracking-wider text-[var(--text-muted)]">{{ t('honorsMetaObtain') }}</dt>
            <dd class="text-[var(--text-primary)]">{{ obtainHint }}</dd>
          </div>
          <div v-if="craft" class="px-3.5 py-2.5 space-y-0.5">
            <dt class="text-[10.5px] uppercase tracking-wider text-[var(--text-muted)]">{{ t('honorsMetaCraft') }}</dt>
            <dd class="text-[var(--text-secondary)]">{{ craft }}</dd>
          </div>
          <div class="px-3.5 py-2.5 flex items-center justify-between gap-2">
            <dt class="text-[10.5px] uppercase tracking-wider text-[var(--text-muted)]">{{ t('honorsMetaHolder') }}</dt>
            <dd class="font-medium text-[var(--text-primary)] truncate">
              {{ holderName }} <span class="font-mono text-[11px] text-[var(--accent-strong)]">({{ holderId }})</span>
            </dd>
          </div>
        </dl>

        <div class="flex flex-wrap items-center gap-2">
          <DfButton size="xs" variant="outline" @click="toggleFlip">
            <RotateCw class="h-3.5 w-3.5" />
            <span>{{ isFlipped ? t('honorsFlipToFront') : t('honorsFlipToBack') }}</span>
          </DfButton>
          <DfButton size="xs" :variant="autoSpin ? 'accent-soft' : 'outline'" @click="autoSpin = !autoSpin">
            <Pause v-if="autoSpin" class="h-3.5 w-3.5" />
            <Play v-else class="h-3.5 w-3.5" />
            <span>{{ t('honorsAutoSpin') }}</span>
          </DfButton>
          <DfButton size="xs" variant="outline" @click="openZoom">
            <Maximize2 class="h-3.5 w-3.5" />
            <span>{{ t('honorsZoomIn') }}</span>
          </DfButton>
          <DfButton
            v-if="owned"
            size="xs"
            :variant="isFeatured ? 'accent-soft' : 'primary'"
            :loading="featuredBusy"
            @click="emit('set-featured', badge.id)"
          >
            <Star class="h-3.5 w-3.5" />
            <span>{{ isFeatured ? t('honorsFeaturedBadge') : t('honorsSetFeatured') }}</span>
          </DfButton>
          <DfButton v-if="owned" size="xs" variant="outline" :loading="exportBusy" @click="downloadCard">
            <Download class="h-3.5 w-3.5" />
            <span>{{ t('honorsExportPng') }}</span>
          </DfButton>
        </div>
      </div>
    </div>

    <!-- Fullscreen Loupe Overlay -->
    <DialogRoot :open="zoomOpen && Boolean(badge)" @update:open="onZoomOpenChange">
      <DialogPortal>
        <DialogOverlay class="fixed inset-0 z-[var(--z-inspect)] bg-black/88 backdrop-blur-xl" />
        <DialogContent
          class="fixed inset-0 z-[var(--z-inspect)] flex flex-col items-center justify-center p-6 select-none outline-none"
          aria-modal="true"
          :aria-label="title"
          @mousedown.self="zoomOpen = false"
        >
          <template v-if="badge">
            <VisuallyHidden>
              <DialogTitle>{{ title }}</DialogTitle>
              <DialogDescription>{{ t('honorsZoomIn') }}</DialogDescription>
            </VisuallyHidden>
            <div class="absolute top-4 right-4 flex items-center gap-2 z-20">
              <button
                v-for="s in ([1, 1.5, 2] as const)"
                :key="s"
                type="button"
                class="h-8 px-3 rounded-lg border text-xs font-mono cursor-pointer"
                :class="zoomScale === s ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-white/20 bg-black/50 text-slate-200'"
                @click="setZoomScale(s)"
              >
                {{ s }}x
              </button>
              <button
                type="button"
                class="h-8 w-8 rounded-lg border border-white/20 bg-black/50 text-slate-200 grid place-items-center cursor-pointer"
                :aria-label="t('close')"
                @click="zoomOpen = false"
              >
                <X class="h-4 w-4" />
              </button>
            </div>
            <div
              class="w-full max-w-[340px] h-[340px] sm:w-[400px] sm:max-w-[400px] sm:h-[400px] flex items-center justify-center cursor-grab active:cursor-grabbing"
              :style="{ perspective: '1200px', transform: `translate3d(${panX}px, ${panY}px, 0) scale(${zoomScale})` }"
              @pointerdown="onZoomDown"
              @pointermove="onZoomMove"
              @pointerup="dragging = false"
              @pointercancel="dragging = false"
              @click="onZoomClick"
            >
              <div
                class="df-ornament df-ornament-lg"
                :class="{ 'is-flipping': isFlipping, 'is-spinning': autoSpin, 'is-locked': !owned }"
                :style="ornamentStyle"
              >
                <div class="df-face df-front">
                  <img v-if="badge.image_url" :src="badge.image_url" :alt="title" class="w-full h-full object-contain" draggable="false" />
                  <div v-else class="w-full h-full" v-html="frontSvg" />
                  <div class="df-sheen" :style="sheenStyle" />
                  <div class="df-specular" :style="specularStyle" />
                </div>
                <div class="df-face df-back">
                  <div class="w-full h-full" v-html="backSvg" />
                  <div class="df-sheen" :style="sheenStyle" />
                  <div class="df-specular" :style="specularStyle" />
                </div>
              </div>
            </div>
          </template>
        </DialogContent>
      </DialogPortal>
    </DialogRoot>
  </DfModal>
</template>

<style scoped>
.df-stage {
  perspective: 1100px;
  background: radial-gradient(circle at 50% 38%, rgba(223, 160, 72, 0.22) 0%, rgba(16, 22, 38, 0.96) 58%, rgba(8, 12, 22, 0.99) 100%);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.08), inset 0 0 36px rgba(0, 0, 0, 0.65);
}
.df-stage-glow {
  position: absolute;
  width: 210px;
  height: 210px;
  border-radius: 9999px;
  background: radial-gradient(circle, rgba(248, 202, 122, 0.32), transparent 68%);
  filter: blur(18px);
}
.df-ornament {
  position: relative;
  width: 196px;
  height: 196px;
  transform-style: preserve-3d;
  transition: transform 0.14s ease-out;
  will-change: transform;
  z-index: 10;
}
.df-ornament-lg {
  width: 310px;
  height: 310px;
}
.df-ornament.is-flipping {
  transition: transform 0.68s cubic-bezier(0.22, 1, 0.36, 1);
}
.df-ornament.is-spinning {
  animation: df-turntable-spin 8s linear infinite;
}
.df-ornament.is-locked {
  filter: grayscale(0.88) brightness(0.75);
}
.df-face {
  position: absolute;
  inset: 0;
  backface-visibility: hidden;
  -webkit-backface-visibility: hidden;
  filter: drop-shadow(0 18px 26px rgba(0, 0, 0, 0.58));
}
.df-back {
  transform: rotateY(180deg);
}
.df-sheen,
.df-specular {
  position: absolute;
  inset: 0;
  pointer-events: none;
  border-radius: 9999px;
}
.df-sheen {
  mix-blend-mode: overlay;
  opacity: 0.72;
}
.df-specular {
  mix-blend-mode: screen;
  opacity: 0.52;
}
.df-pedestal-shadow {
  width: 126px;
  height: 14px;
  margin-top: 12px;
  border-radius: 9999px;
  background: radial-gradient(ellipse at center, rgba(0, 0, 0, 0.72) 0%, transparent 72%);
}
@keyframes df-turntable-spin {
  0% { transform: rotateX(8deg) rotateY(0deg); }
  50% { transform: rotateX(-6deg) rotateY(180deg); }
  100% { transform: rotateX(8deg) rotateY(360deg); }
}
</style>
