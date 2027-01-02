<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref, watch } from 'vue'
import { Image as ImageIcon, ImagePlus } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import {
  resolveStandingPortraitUrl,
  type StandingPortraitDraftPayload,
  type StandingPortraitExpressions,
  type StandingPortraitRef,
} from '@/api/modules/standingPortraits'
import { useAppLocale } from '@/lib/i18n'

const StandingPortraitDrawer = defineAsyncComponent(() => import('./StandingPortraitDrawer.vue'))

const standingPortrait = defineModel<StandingPortraitRef | null>('standingPortrait', { default: null })
const standingPortraitExpressions = defineModel<StandingPortraitExpressions>('standingPortraitExpressions', {
  default: () => ({}),
})
const voiceProfile = defineModel<string>('voiceProfile', { default: '' })

withDefaults(defineProps<{
  characterName?: string
  language?: string
  disabled?: boolean
  testId?: string
}>(), {
  characterName: '',
  language: '',
  disabled: false,
  testId: 'open-standing-portrait-btn',
})

const emit = defineEmits<{
  updated: [payload: StandingPortraitDraftPayload]
}>()

const { t } = useAppLocale()
const drawerOpen = ref(false)
const previewUrl = ref('')
let loadVersion = 0
let isUnmounted = false

const expressionCount = computed(() =>
  Object.values(standingPortraitExpressions.value || {}).filter(item => Boolean(item?.asset_id)).length,
)

watch(
  () => standingPortrait.value?.asset_id || '',
  async (assetId) => {
    const version = ++loadVersion
    if (!assetId || standingPortrait.value?.kind !== 'upload') {
      previewUrl.value = ''
      return
    }
    try {
      const url = await resolveStandingPortraitUrl(standingPortrait.value)
      if (!isUnmounted && version === loadVersion) previewUrl.value = url
    } catch {
      if (!isUnmounted && version === loadVersion) previewUrl.value = ''
    }
  },
  { immediate: true },
)

function handleDraftSaved(payload: StandingPortraitDraftPayload) {
  standingPortrait.value = payload.standing_portrait
  standingPortraitExpressions.value = { ...(payload.standing_portrait_expressions || {}) }
  if (payload.voice_profile !== undefined) voiceProfile.value = payload.voice_profile
  emit('updated', payload)
}

onBeforeUnmount(() => {
  isUnmounted = true
  loadVersion += 1
})
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3 py-2.5 flex items-center justify-between gap-3">
    <div class="flex items-center gap-2.5 min-w-0">
      <div class="h-11 w-9 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] overflow-hidden grid place-items-center shrink-0">
        <img v-if="previewUrl" :src="previewUrl" :alt="characterName || t('portraitTabMain')" class="h-full w-full object-contain" />
        <ImageIcon v-else class="h-4 w-4 text-[var(--text-muted)] opacity-60" aria-hidden="true" />
      </div>
      <div class="min-w-0 space-y-1">
        <div class="text-xs font-semibold text-[var(--text-primary)] truncate">{{ t('portraitTabMain') }}</div>
        <div class="flex flex-wrap items-center gap-1.5">
          <DfBadge :variant="standingPortrait?.asset_id ? 'success' : 'neutral'" size="sm">
            {{ standingPortrait?.asset_id ? t('portraitStatusReady') : t('portraitNoImageYet') }}
          </DfBadge>
          <DfBadge v-if="expressionCount > 0" variant="accent" size="sm">
            {{ t('galCastExpressionCount', { count: expressionCount }) }}
          </DfBadge>
        </div>
      </div>
    </div>

    <DfButton
      size="xs"
      variant="outline"
      :disabled="disabled"
      :data-testid="testId"
      @click="drawerOpen = true"
    >
      <ImagePlus class="h-3.5 w-3.5" aria-hidden="true" />
      <span>{{ t('portraitDrawerTitle') }}</span>
    </DfButton>

    <StandingPortraitDrawer
      v-if="drawerOpen"
      v-model:open="drawerOpen"
      :character-name="characterName"
      :language="language"
      :standing-portrait="standingPortrait"
      :standing-portrait-expressions="standingPortraitExpressions"
      :voice-profile="voiceProfile"
      @save-draft="handleDraftSaved"
    />
  </div>
</template>
