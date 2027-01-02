<script setup lang="ts">
import { prepareSkin } from './splatAssets'
import { computed, ref } from 'vue'
import { Dices, Loader2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfPopover from '@/components/ui/DfPopover.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { errorMessage } from '@/api/client'
import { catalogApi } from '@/api/modules/catalog'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  gameKey: string
  ruleId?: string
  disabled?: boolean
}>(), { disabled: false })

const emit = defineEmits<{
  created: [sceneId: string]
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const open = ref(false)
const busy = ref(false)
const genre = ref<string>('auto')
const theme = ref<string>('auto')
const ambush = ref(false)
const night = ref(false)

const genreOptions = computed(() => [
  { id: 'auto', label: t('tacticalStyleGenreAuto') },
  { id: 'fantasy', label: t('tacticalStyleGenreFantasy') },
  { id: 'noir', label: t('tacticalStyleGenreNoir') },
  { id: 'wuxia', label: t('tacticalStyleGenreWuxia') },
  { id: 'cyberpunk', label: t('tacticalStyleGenreCyberpunk') },
])

const themeOptions = computed(() => [
  { id: 'auto', label: t('tacticalProceduralThemeAuto') },
  { id: 'cave', label: t('tacticalProceduralThemeCave') },
  { id: 'interior', label: t('tacticalProceduralThemeInterior') },
  { id: 'forest', label: t('tacticalProceduralThemeForest') },
  { id: 'swamp', label: t('tacticalProceduralThemeSwamp') },
  { id: 'riverside', label: t('tacticalProceduralThemeRiverside') },
  { id: 'field', label: t('tacticalProceduralThemeField') },
])

async function generate() {
  if (!props.gameKey || busy.value || props.disabled) return
  busy.value = true
  try {
    const res = await catalogApi.generateProceduralTacticalScene(props.gameKey, {
      ...(theme.value !== 'auto' ? { theme: theme.value } : {}),
      ...(genre.value !== 'auto' ? { genre: genre.value } : {}),
      seed: `${Date.now()}-${Math.floor(Math.random() * 1e6)}`,
      ambush: ambush.value,
      night: night.value,
      activate: true,
    })
    void prepareSkin(res.scene, props.ruleId)
    const sceneId = String(res.scene_id || res.scene?.canonical_id || '')
    toast.success(t('tacticalProceduralCreated'))
    open.value = false
    if (sceneId) emit('created', sceneId)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <DfPopover v-model:open="open" align="end" content-class="w-72 max-w-[calc(100vw-1.5rem)] p-3 space-y-3">
    <template #trigger>
      <DfButton
        size="xs"
        variant="outline"
        :disabled="disabled || busy"
        :title="t('tacticalProceduralBtn')"
        data-testid="tactical-procedural-btn"
      >
        <Loader2 v-if="busy" class="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
        <Dices v-else class="h-3.5 w-3.5" aria-hidden="true" />
        <span class="hidden xl:inline">{{ t('tacticalProceduralBtn') }}</span>
      </DfButton>
    </template>

    <div class="space-y-2.5 text-xs">
      <div class="space-y-0.5">
        <div class="font-semibold text-[var(--text-primary)]">{{ t('tacticalProceduralTitle') }}</div>
        <p class="text-[11px] text-[var(--text-muted)]">{{ t('tacticalProceduralDesc') }}</p>
      </div>

      <div class="space-y-1">
        <div class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('tacticalStyleGenreLabel') }}</div>
        <div class="flex flex-wrap gap-1">
          <DfButton
            v-for="opt in genreOptions"
            :key="opt.id"
            size="xs"
            :variant="genre === opt.id ? 'accent-soft' : 'outline'"
            :aria-pressed="genre === opt.id"
            @click="genre = opt.id"
          >
            {{ opt.label }}
          </DfButton>
        </div>
      </div>

      <div class="space-y-1">
        <div class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('tacticalStyleThemeLabel') }}</div>
        <div class="grid grid-cols-2 gap-1.5">
          <DfButton
            v-for="opt in themeOptions"
            :key="opt.id"
            size="xs"
            :variant="theme === opt.id ? 'accent-soft' : 'outline'"
            :aria-pressed="theme === opt.id"
            @click="theme = opt.id"
          >
            {{ opt.label }}
          </DfButton>
        </div>
      </div>

      <div class="flex items-center justify-between gap-2 pt-1 border-t border-[var(--border-subtle)]">
        <label class="inline-flex items-center gap-1.5 text-[var(--text-secondary)] cursor-pointer">
          <DfSwitch v-model="ambush" :label="t('tacticalProceduralAmbush')" />
          <span>{{ t('tacticalProceduralAmbush') }}</span>
        </label>
        <label class="inline-flex items-center gap-1.5 text-[var(--text-secondary)] cursor-pointer">
          <DfSwitch v-model="night" :label="t('tacticalProceduralNight')" />
          <span>{{ t('tacticalProceduralNight') }}</span>
        </label>
      </div>

      <DfButton
        size="sm"
        variant="primary"
        class="w-full"
        :loading="busy"
        :disabled="disabled || busy"
        data-testid="tactical-procedural-submit"
        @click="generate"
      >
        <Dices class="h-3.5 w-3.5" aria-hidden="true" />
        <span>{{ t('tacticalProceduralGenerate') }}</span>
      </DfButton>
    </div>
  </DfPopover>
</template>
