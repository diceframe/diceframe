<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { SliderRange, SliderRoot, SliderThumb, SliderTrack } from 'reka-ui'
import { Eraser, Image as ImageIcon, RotateCcw } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { useAppLocale } from '@/lib/i18n'
import { dataUrlToRawBase64, matImageDataUrl } from './utils/canvasMatting'

const props = withDefaults(defineProps<{
  sourceDataUrl: string
  initialTolerance?: number
  initialFeather?: number
  busy?: boolean
}>(), {
  initialTolerance: 42,
  initialFeather: 2,
  busy: false,
})

const emit = defineEmits<{
  keepOriginal: [payload: { dataUrl: string; base64: string }]
  apply: [payload: { dataUrl: string; base64: string; tolerance: number; feather: number; removedPixels: number }]
  cancel: []
}>()

const { t } = useAppLocale()

const tolerance = ref<number[]>([props.initialTolerance])
const feather = ref<number[]>([props.initialFeather])
const showOriginal = ref(false)
const processing = ref(false)
const processError = ref('')
const previewDataUrl = ref('')
const previewBase64 = ref('')
const removedPixels = ref(0)

let debounceTimer: ReturnType<typeof setTimeout> | null = null
let runSeq = 0

const toleranceValue = computed(() => tolerance.value[0] ?? 42)
const featherValue = computed(() => feather.value[0] ?? 2)
const displayUrl = computed(() => (showOriginal.value ? props.sourceDataUrl : (previewDataUrl.value || props.sourceDataUrl)))

function clearTimer() {
  if (debounceTimer !== null) {
    clearTimeout(debounceTimer)
    debounceTimer = null
  }
}

async function runMatting() {
  const src = props.sourceDataUrl
  if (!src) {
    previewDataUrl.value = ''
    previewBase64.value = ''
    removedPixels.value = 0
    return
  }
  const seq = ++runSeq
  processing.value = true
  processError.value = ''
  try {
    const result = await matImageDataUrl(src, {
      tolerance: toleranceValue.value,
      feather: featherValue.value,
    })
    if (seq !== runSeq) return
    previewDataUrl.value = result.dataUrl
    previewBase64.value = result.base64
    removedPixels.value = result.removedPixels
  } catch (err) {
    if (seq !== runSeq) return
    processError.value = err instanceof Error ? err.message : t('portraitMattingFailed')
    previewDataUrl.value = ''
    previewBase64.value = ''
    removedPixels.value = 0
  } finally {
    if (seq === runSeq) processing.value = false
  }
}

function scheduleMatting(immediate = false) {
  clearTimer()
  if (immediate) {
    void runMatting()
    return
  }
  debounceTimer = setTimeout(() => {
    debounceTimer = null
    void runMatting()
  }, 120)
}

function resetParams() {
  tolerance.value = [props.initialTolerance]
  feather.value = [props.initialFeather]
  showOriginal.value = false
}

function handleKeepOriginal() {
  if (!props.sourceDataUrl) return
  emit('keepOriginal', {
    dataUrl: props.sourceDataUrl,
    base64: dataUrlToRawBase64(props.sourceDataUrl),
  })
}

function handleApply() {
  if (!previewDataUrl.value || !previewBase64.value) return
  emit('apply', {
    dataUrl: previewDataUrl.value,
    base64: previewBase64.value,
    tolerance: toleranceValue.value,
    feather: featherValue.value,
    removedPixels: removedPixels.value,
  })
}

watch(() => props.sourceDataUrl, () => scheduleMatting(true), { immediate: true })
watch([toleranceValue, featherValue], () => scheduleMatting(false))

onBeforeUnmount(() => {
  runSeq += 1
  clearTimer()
})
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3.5 space-y-3.5">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2 min-w-0">
        <Eraser class="h-4 w-4 text-[var(--accent-strong)] shrink-0" aria-hidden="true" />
        <span class="text-sm font-semibold text-[var(--text-primary)] truncate">{{ t('portraitMattingTitle') }}</span>
        <DfBadge v-if="!processing && removedPixels > 0" variant="accent" size="sm">
          {{ t('portraitMattingRemovedPixels', { count: removedPixels }) }}
        </DfBadge>
        <DfBadge v-else-if="processing" variant="info" size="sm">
          {{ t('portraitMattingProcessing') }}
        </DfBadge>
      </div>

      <label class="inline-flex items-center gap-2 text-xs text-[var(--text-secondary)] cursor-pointer select-none">
        <span>{{ t('portraitMattingCompareOriginal') }}</span>
        <DfSwitch v-model="showOriginal" :label="t('portraitMattingCompareOriginal')" />
      </label>
    </div>

    <div
      class="portrait-checkerboard relative mx-auto flex h-72 w-full items-center justify-center overflow-hidden rounded-xl border border-[var(--border-default)]"
    >
      <img
        v-if="displayUrl"
        :src="displayUrl"
        :alt="t('portraitMattingPreviewAlt')"
        class="max-h-full max-w-full object-contain select-none"
      />
      <div v-else class="flex flex-col items-center gap-1.5 text-xs text-[var(--text-muted)]">
        <ImageIcon class="h-6 w-6 opacity-60" aria-hidden="true" />
        <span>{{ t('portraitNoImageYet') }}</span>
      </div>
    </div>

    <DfAlert v-if="processError" variant="warning">
      {{ processError }}
    </DfAlert>

    <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
      <div class="space-y-2">
        <div class="flex items-center justify-between text-xs">
          <span class="font-medium text-[var(--text-secondary)]">{{ t('portraitMattingTolerance') }}</span>
          <span class="font-mono text-[var(--text-primary)]">{{ toleranceValue }}</span>
        </div>
        <SliderRoot
          v-model="tolerance"
          :min="0"
          :max="100"
          :step="1"
          :disabled="busy"
          :aria-label="t('portraitMattingTolerance')"
          class="relative flex h-5 w-full touch-none select-none items-center cursor-pointer"
        >
          <SliderTrack class="relative h-1.5 w-full grow overflow-hidden rounded-full bg-[var(--bg-surface-3)]">
            <SliderRange class="absolute h-full bg-[var(--accent)]" />
          </SliderTrack>
          <SliderThumb
            class="block h-4 w-4 rounded-full border border-[var(--accent-border)] bg-[var(--text-primary)] shadow-sm transition-transform focus-visible:ring-2 focus-visible:ring-[var(--accent-soft)] focus-visible:outline-offset-2"
            :aria-label="t('portraitMattingTolerance')"
          />
        </SliderRoot>
      </div>

      <div class="space-y-2">
        <div class="flex items-center justify-between text-xs">
          <span class="font-medium text-[var(--text-secondary)]">{{ t('portraitMattingFeather') }}</span>
          <span class="font-mono text-[var(--text-primary)]">{{ featherValue }} px</span>
        </div>
        <SliderRoot
          v-model="feather"
          :min="0"
          :max="4"
          :step="1"
          :disabled="busy"
          :aria-label="t('portraitMattingFeather')"
          class="relative flex h-5 w-full touch-none select-none items-center cursor-pointer"
        >
          <SliderTrack class="relative h-1.5 w-full grow overflow-hidden rounded-full bg-[var(--bg-surface-3)]">
            <SliderRange class="absolute h-full bg-[var(--accent)]" />
          </SliderTrack>
          <SliderThumb
            class="block h-4 w-4 rounded-full border border-[var(--accent-border)] bg-[var(--text-primary)] shadow-sm transition-transform focus-visible:ring-2 focus-visible:ring-[var(--accent-soft)] focus-visible:outline-offset-2"
            :aria-label="t('portraitMattingFeather')"
          />
        </SliderRoot>
      </div>
    </div>

    <div class="flex flex-wrap items-center justify-between gap-2 pt-1">
      <DfButton size="xs" variant="ghost" :disabled="busy" @click="resetParams">
        <RotateCcw class="h-3.5 w-3.5" aria-hidden="true" />
        <span>{{ t('reset') }}</span>
      </DfButton>

      <div class="flex flex-wrap items-center gap-2">
        <DfButton size="sm" variant="outline" :disabled="busy" @click="emit('cancel')">
          {{ t('cancel') }}
        </DfButton>
        <DfButton size="sm" variant="default" :disabled="busy || !sourceDataUrl" @click="handleKeepOriginal">
          {{ t('portraitMattingKeepOriginal') }}
        </DfButton>
        <DfButton
          size="sm"
          variant="primary"
          data-testid="matting-apply-save-btn"
          :loading="busy || processing"
          :disabled="!previewDataUrl || !previewBase64"
          @click="handleApply"
        >
          {{ t('portraitMattingApplyAndSave') }}
        </DfButton>
      </div>
    </div>
  </div>
</template>

<style scoped>
.portrait-checkerboard {
  background-color: var(--bg-surface-2);
  background-image:
    linear-gradient(45deg, var(--bg-surface-3) 25%, transparent 25%),
    linear-gradient(-45deg, var(--bg-surface-3) 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, var(--bg-surface-3) 75%),
    linear-gradient(-45deg, transparent 75%, var(--bg-surface-3) 75%);
  background-size: 16px 16px;
  background-position: 0 0, 0 8px, 8px -8px, -8px 0;
}
</style>
