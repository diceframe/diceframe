<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { Image as ImageIcon, Sparkles, Upload, X } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfPopover from '@/components/ui/DfPopover.vue'
import {
  CANONICAL_EMOTIONS,
  COMMON_EXPRESSION_PRESETS,
  MAX_STANDING_PORTRAIT_BYTES,
  STANDING_PORTRAIT_ACCEPT,
  resolveStandingPortraitUrl,
  standingPortraitsApi,
  type CanonicalEmotion,
  type StandingPortraitExpressions,
  type StandingPortraitRef,
} from '@/api/modules/standingPortraits'
import { fileToRawBase64 } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'

const expressions = defineModel<StandingPortraitExpressions>('expressions', {
  default: () => ({}),
})

const props = withDefaults(defineProps<{
  mainPortrait?: StandingPortraitRef | null
  characterPrompt?: string
  style?: string
  ownerId?: string
  disabled?: boolean
}>(), {
  mainPortrait: null,
  characterPrompt: '',
  style: '',
  ownerId: '',
  disabled: false,
})

const emit = defineEmits<{
  assetUploaded: [emotion: CanonicalEmotion, ref: StandingPortraitRef]
  assetGenerated: [emotion: CanonicalEmotion, ref: StandingPortraitRef]
  cleared: [emotion: CanonicalEmotion]
  error: [message: string]
}>()

const { t } = useAppLocale()

const EMOTION_LABEL_KEYS: Record<CanonicalEmotion, string> = {
  neutral: 'portraitEmotionNeutral',
  happy: 'portraitEmotionHappy',
  shy: 'portraitEmotionShy',
  angry: 'portraitEmotionAngry',
  sad: 'portraitEmotionSad',
  surprised: 'portraitEmotionSurprised',
  serious: 'portraitEmotionSerious',
  smug: 'portraitEmotionSmug',
}

const previewUrls = reactive<Partial<Record<CanonicalEmotion, string>>>({})
const uploadPopovers = reactive<Partial<Record<CanonicalEmotion, boolean>>>({})
const busyEmotion = ref<CanonicalEmotion | ''>('')
const batchGenerating = ref(false)
const batchProgress = ref({ current: 0, total: 0 })
const localError = ref('')

let isUnmounted = false
const loadVersions = reactive<Partial<Record<CanonicalEmotion, number>>>({})

const filledCount = computed(() =>
  CANONICAL_EMOTIONS.filter(emotion => Boolean(expressions.value?.[emotion]?.asset_id)).length,
)

const missingCommonPresets = computed(() =>
  COMMON_EXPRESSION_PRESETS.filter(emotion => !expressions.value?.[emotion]?.asset_id),
)

const canGenerate = computed(() =>
  Boolean(props.mainPortrait?.asset_id) && !props.disabled && !batchGenerating.value && !busyEmotion.value,
)

function emotionLabel(emotion: CanonicalEmotion): string {
  return t(EMOTION_LABEL_KEYS[emotion])
}

function reportError(message: string) {
  localError.value = message
  emit('error', message)
}

function updateSlot(emotion: CanonicalEmotion, refItem: StandingPortraitRef | null) {
  const next: StandingPortraitExpressions = { ...(expressions.value || {}) }
  if (refItem) {
    next[emotion] = refItem
  } else {
    delete next[emotion]
  }
  expressions.value = next
}

async function syncSlotPreview(emotion: CanonicalEmotion, refItem?: StandingPortraitRef) {
  const version = (loadVersions[emotion] ?? 0) + 1
  loadVersions[emotion] = version
  if (!refItem?.asset_id) {
    previewUrls[emotion] = ''
    return
  }
  try {
    const url = await resolveStandingPortraitUrl(refItem)
    if (isUnmounted || loadVersions[emotion] !== version) return
    previewUrls[emotion] = url
  } catch {
    if (isUnmounted || loadVersions[emotion] !== version) return
    previewUrls[emotion] = ''
  }
}

watch(
  () => CANONICAL_EMOTIONS.map(emotion => expressions.value?.[emotion]?.asset_id || '').join('|'),
  () => {
    for (const emotion of CANONICAL_EMOTIONS) {
      void syncSlotPreview(emotion, expressions.value?.[emotion])
    }
  },
  { immediate: true },
)

async function handleUpload(emotion: CanonicalEmotion, file: File | null) {
  if (!file || props.disabled) return
  if (!['image/png', 'image/webp'].includes(file.type)) {
    reportError(t('portraitUnsupportedFormat'))
    return
  }
  if (file.size > MAX_STANDING_PORTRAIT_BYTES) {
    reportError(t('portraitFileTooLarge'))
    return
  }
  localError.value = ''
  busyEmotion.value = emotion
  try {
    const base64 = await fileToRawBase64(file, MAX_STANDING_PORTRAIT_BYTES)
    const result = await standingPortraitsApi.upload(base64, file.name)
    if (!result.ok || !result.standing_portrait) {
      reportError(result.error || t('portraitUploadFailed'))
      return
    }
    updateSlot(emotion, result.standing_portrait)
    uploadPopovers[emotion] = false
    emit('assetUploaded', emotion, result.standing_portrait)
  } catch (err) {
    reportError(err instanceof Error ? err.message : t('portraitUploadFailed'))
  } finally {
    if (!isUnmounted) busyEmotion.value = ''
  }
}

async function generateOne(emotion: CanonicalEmotion): Promise<boolean> {
  const refAssetId = props.mainPortrait?.asset_id
  if (!refAssetId) {
    reportError(t('portraitExpressionNeedMain'))
    return false
  }
  const promptBase = props.characterPrompt.trim() || t('portraitExpressionDefaultPrompt')
  localError.value = ''
  busyEmotion.value = emotion
  try {
    const result = await standingPortraitsApi.generate({
      prompt: promptBase,
      owner_id: props.ownerId || undefined,
      style: props.style.trim() || undefined,
      reference_asset_id: refAssetId,
      emotion,
      remove_bg: true,
      preview_only: false,
    })
    if (!result.ok || !result.standing_portrait) {
      reportError(result.error || t('portraitGenerateFailed'))
      return false
    }
    updateSlot(emotion, result.standing_portrait)
    emit('assetGenerated', emotion, result.standing_portrait)
    return true
  } catch (err) {
    reportError(err instanceof Error ? err.message : t('portraitGenerateFailed'))
    return false
  } finally {
    if (!isUnmounted) busyEmotion.value = ''
  }
}

async function handleGenerateCommonPresets() {
  if (!props.mainPortrait?.asset_id) {
    reportError(t('portraitExpressionNeedMain'))
    return
  }
  const targets = [...missingCommonPresets.value]
  if (!targets.length) return
  batchGenerating.value = true
  batchProgress.value = { current: 0, total: targets.length }
  try {
    for (let i = 0; i < targets.length; i += 1) {
      if (isUnmounted) break
      const emotion = targets[i]!
      batchProgress.value = { current: i + 1, total: targets.length }
      const ok = await generateOne(emotion)
      if (!ok) break
    }
  } finally {
    if (!isUnmounted) {
      batchGenerating.value = false
      batchProgress.value = { current: 0, total: 0 }
    }
  }
}

function handleClear(emotion: CanonicalEmotion) {
  if (props.disabled || !expressions.value?.[emotion]) return
  localError.value = ''
  updateSlot(emotion, null)
  emit('cleared', emotion)
}

onBeforeUnmount(() => {
  isUnmounted = true
})
</script>

<template>
  <div class="space-y-3.5">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2 min-w-0">
        <span class="text-sm font-semibold text-[var(--text-primary)]">{{ t('portraitExpressionsTitle') }}</span>
        <DfBadge variant="neutral" size="sm">{{ filledCount }} / {{ CANONICAL_EMOTIONS.length }}</DfBadge>
      </div>

      <DfButton
        size="xs"
        variant="accent-soft"
        :loading="batchGenerating"
        :disabled="!canGenerate || !missingCommonPresets.length"
        data-testid="generate-common-expressions-btn"
        @click="handleGenerateCommonPresets"
      >
        <Sparkles class="h-3.5 w-3.5" aria-hidden="true" />
        <span v-if="batchGenerating">
          {{ t('portraitExpressionsBatchProgress', { current: batchProgress.current, total: batchProgress.total }) }}
        </span>
        <span v-else>{{ t('portraitExpressionsBatchFill') }}</span>
      </DfButton>
    </div>

    <DfAlert v-if="!mainPortrait?.asset_id" variant="info">
      {{ t('portraitExpressionNeedMain') }}
    </DfAlert>

    <DfAlert v-if="localError" variant="danger">
      {{ localError }}
    </DfAlert>

    <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
      <div
        v-for="emotion in CANONICAL_EMOTIONS"
        :key="emotion"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-2 flex flex-col gap-2"
        :data-testid="`expression-slot-${emotion}`"
      >
        <div class="flex items-center justify-between gap-1.5 min-w-0">
          <span class="text-xs font-semibold text-[var(--text-primary)] truncate">{{ emotionLabel(emotion) }}</span>
          <DfBadge
            :variant="expressions?.[emotion]?.asset_id ? 'success' : (emotion === 'neutral' && mainPortrait?.asset_id ? 'accent' : 'neutral')"
            size="sm"
          >
            {{
              expressions?.[emotion]?.asset_id
                ? t('portraitStatusReady')
                : (emotion === 'neutral' && mainPortrait?.asset_id ? t('portraitStatusFallbackMain') : t('portraitStatusEmpty'))
            }}
          </DfBadge>
        </div>

        <div class="expression-checkerboard relative h-28 w-full overflow-hidden rounded-lg border border-[var(--border-subtle)] flex items-center justify-center">
          <img
            v-if="previewUrls[emotion]"
            :src="previewUrls[emotion]"
            :alt="emotionLabel(emotion)"
            class="max-h-full max-w-full object-contain select-none"
          />
          <ImageIcon v-else class="h-5 w-5 text-[var(--text-muted)] opacity-55" aria-hidden="true" />
        </div>

        <div class="flex items-center gap-1">
          <DfPopover v-model:open="uploadPopovers[emotion]" align="start" width="w-64">
            <template #trigger>
              <DfButton
                size="xs"
                variant="outline"
                class="flex-1 px-2"
                :disabled="disabled || batchGenerating || busyEmotion === emotion"
                :aria-label="t('portraitUploadForEmotion', { emotion: emotionLabel(emotion) })"
                :title="t('portraitUploadForEmotion', { emotion: emotionLabel(emotion) })"
              >
                <Upload class="h-3 w-3" aria-hidden="true" />
              </DfButton>
            </template>
            <div class="p-1.5 space-y-1.5">
              <p class="text-xs font-medium text-[var(--text-secondary)]">{{ emotionLabel(emotion) }}</p>
              <DfFilePicker
                :accept="STANDING_PORTRAIT_ACCEPT"
                :disabled="disabled || busyEmotion === emotion"
                :button-label="t('portraitUploadBtn')"
                :placeholder="t('portraitUploadHint')"
                @change="(file) => handleUpload(emotion, file)"
              />
            </div>
          </DfPopover>

          <DfButton
            size="xs"
            variant="accent-soft"
            class="flex-1 px-2"
            :loading="busyEmotion === emotion && !batchGenerating"
            :disabled="!canGenerate"
            :aria-label="t('portraitGenerateForEmotion', { emotion: emotionLabel(emotion) })"
            :title="t('portraitGenerateForEmotion', { emotion: emotionLabel(emotion) })"
            :data-testid="`expression-generate-${emotion}`"
            @click="generateOne(emotion)"
          >
            <Sparkles class="h-3 w-3" aria-hidden="true" />
          </DfButton>

          <DfButton
            size="xs"
            variant="ghost"
            class="px-2"
            :disabled="disabled || batchGenerating || !expressions?.[emotion]?.asset_id"
            :aria-label="t('portraitClearForEmotion', { emotion: emotionLabel(emotion) })"
            :title="t('portraitClearForEmotion', { emotion: emotionLabel(emotion) })"
            :data-testid="`expression-clear-${emotion}`"
            @click="handleClear(emotion)"
          >
            <X class="h-3 w-3" aria-hidden="true" />
          </DfButton>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.expression-checkerboard {
  background-color: var(--bg-surface-2);
  background-image:
    linear-gradient(45deg, var(--bg-surface-3) 25%, transparent 25%),
    linear-gradient(-45deg, var(--bg-surface-3) 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, var(--bg-surface-3) 75%),
    linear-gradient(-45deg, transparent 75%, var(--bg-surface-3) 75%);
  background-size: 12px 12px;
  background-position: 0 0, 0 6px, 6px -6px, -6px 0;
}
</style>
