<script setup lang="ts">
import { computed } from 'vue'
import { ImagePlus, Settings, Sparkles, Wallpaper, Wand2, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { StageAutoPortraitPolicy } from '@/api/endpoints'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  mode?: 'gal' | 'trpg'
  imagegenAvailable: boolean
  policy: StageAutoPortraitPolicy
  isGm?: boolean
  missingSceneBg?: boolean
  missingPortraitCount?: number
  busy?: boolean
  progressText?: string
}>(), {
  mode: 'gal',
  isGm: true,
  missingSceneBg: false,
  missingPortraitCount: 0,
  busy: false,
  progressText: '',
})

const emit = defineEmits<{
  'generate-starter': []
  'generate-scene-bg': []
  'generate-portraits': []
  'enable-auto': []
  'open-portraits': []
  'open-scene-image': []
  'open-settings': []
  dismiss: []
}>()

const { t } = useAppLocale()

const aiStatusLabel = computed(() => {
  if (props.busy && props.progressText) return props.progressText
  if (props.missingPortraitCount > 0) {
    return t('stageGuideMissingWithAi', { count: props.missingPortraitCount })
  }
  return t('stageGuideMissingSceneWithAi')
})
</script>

<template>
  <div
    class="pointer-events-auto mx-auto flex w-fit max-w-[min(100%,64rem)] flex-wrap items-center gap-x-2.5 gap-y-1.5 rounded-2xl df-liquid-pill px-3 py-1.5 text-[var(--text-primary)]"
    role="region"
    :aria-label="imagegenAvailable ? aiStatusLabel : t('stageGuideNoApiTitle')"
    data-testid="stage-asset-guide-bar"
  >
    <template v-if="imagegenAvailable">
      <div class="flex min-w-0 items-center gap-1.5 text-[12.5px] text-[var(--text-secondary)]">
        <Sparkles class="h-3.5 w-3.5 shrink-0 text-[var(--accent-strong)]" aria-hidden="true" />
        <span class="truncate">{{ aiStatusLabel }}</span>
      </div>

      <div class="flex flex-wrap items-center gap-1.5">
        <DfButton
          v-if="mode === 'gal'"
          size="xs"
          variant="primary"
          :loading="busy"
          :disabled="busy"
          data-testid="stage-guide-generate-starter-btn"
          @click="emit('generate-starter')"
        >
          <Wand2 v-if="!busy" class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ t('stageGuideGenerateStarter') }}</span>
        </DfButton>

        <template v-else>
          <DfButton
            v-if="missingSceneBg"
            size="xs"
            variant="primary"
            :loading="busy"
            :disabled="busy"
            data-testid="stage-guide-generate-bg-btn"
            @click="emit('generate-scene-bg')"
          >
            <Wallpaper v-if="!busy" class="h-3.5 w-3.5" aria-hidden="true" />
            <span>{{ t('stageGenerateSceneBgBtn') }}</span>
          </DfButton>
          <DfButton
            v-if="missingPortraitCount > 0"
            size="xs"
            variant="outline"
            :disabled="busy"
            data-testid="stage-guide-generate-portrait-btn"
            @click="emit('generate-portraits')"
          >
            <Sparkles class="h-3.5 w-3.5" aria-hidden="true" />
            <span>{{ t('stageGuideGeneratePortrait') }}</span>
          </DfButton>
        </template>

        <DfButton
          size="xs"
          variant="outline"
          :disabled="busy"
          data-testid="stage-guide-upload-local-btn"
          @click="emit('open-portraits')"
        >
          <ImagePlus class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ t('stageGuideUploadLocal') }}</span>
        </DfButton>

        <DfButton
          v-if="isGm && policy === 'manual'"
          size="xs"
          variant="ghost"
          :disabled="busy"
          :title="t('stagePolicyGuardrailHint')"
          data-testid="stage-guide-enable-auto-btn"
          @click="emit('enable-auto')"
        >
          <span>{{ t('stageGuideEnableAuto') }}</span>
        </DfButton>
      </div>
    </template>

    <template v-else>
      <div class="flex min-w-0 items-center gap-1.5 text-[12.5px]">
        <ImagePlus class="h-3.5 w-3.5 shrink-0 text-[var(--accent-strong)]" aria-hidden="true" />
        <span class="font-medium text-[var(--text-primary)] whitespace-nowrap">{{ t('stageGuideNoApiTitle') }}</span>
        <span class="hidden md:inline text-[var(--text-secondary)] truncate max-w-[34rem]">{{ t('stageGuideNoApiHint') }}</span>
      </div>

      <div class="flex flex-wrap items-center gap-1.5">
        <DfButton
          size="xs"
          variant="primary"
          data-testid="stage-guide-upload-local-btn"
          @click="emit('open-portraits')"
        >
          <ImagePlus class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ t('stageGuideUploadLocal') }}</span>
        </DfButton>

        <DfButton
          size="xs"
          variant="outline"
          data-testid="stage-guide-upload-scene-btn"
          @click="emit('open-scene-image')"
        >
          <Wallpaper class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ t('stageGuideUploadScene') }}</span>
        </DfButton>

        <DfButton
          size="xs"
          variant="outline"
          data-testid="stage-guide-open-settings-btn"
          @click="emit('open-settings')"
        >
          <Settings class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ t('stageGuideOpenSettings') }}</span>
        </DfButton>
      </div>
    </template>

    <DfButton
      size="icon"
      variant="ghost"
      class="h-7 w-7 shrink-0 text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
      :aria-label="t('stageGuideDismiss')"
      :title="t('stageGuideDismiss')"
      data-testid="stage-guide-dismiss-btn"
      @click="emit('dismiss')"
    >
      <X class="h-3.5 w-3.5" aria-hidden="true" />
    </DfButton>
  </div>
</template>
