<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Palette, RefreshCw, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import type { TacticalSceneProjection } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { extractProceduralMapSpec, type ProceduralMapGenre, type ProceduralMapTheme } from './proceduralMapSpec'
import { skinLightColor } from './splatAssets'

const props = withDefaults(defineProps<{
  scene: TacticalSceneProjection | null
  busy?: boolean
}>(), { busy: false })

const emit = defineEmits<{
  apply: [patch: Record<string, unknown>]
}>()

const { t } = useAppLocale()

const spec = computed(() => extractProceduralMapSpec(props.scene))
const genre = ref<string>('auto')
const theme = ref<ProceduralMapTheme>('interior')
const night = ref(false)
const seed = ref<number>(1)

watch(
  () => [props.scene?.canonical_id, spec.value?.genre, spec.value?.theme, spec.value?.night, spec.value?.seed] as const,
  () => {
    const s = spec.value
    genre.value = s?.genre || 'auto'
    theme.value = s?.theme || 'interior'
    night.value = s?.night === true
    seed.value = s?.seed || ((Date.now() & 0xfffffff) >>> 0)
  },
  { immediate: true },
)

const genreOptions = computed(() => [
  { value: 'auto', label: t('tacticalStyleGenreAuto') },
  { value: 'fantasy', label: t('tacticalStyleGenreFantasy') },
  { value: 'noir', label: t('tacticalStyleGenreNoir') },
  { value: 'wuxia', label: t('tacticalStyleGenreWuxia') },
  { value: 'cyberpunk', label: t('tacticalStyleGenreCyberpunk') },
])

const themeOptions = computed(() => [
  { value: 'interior', label: t('tacticalProceduralThemeInterior') },
  { value: 'cave', label: t('tacticalProceduralThemeCave') },
  { value: 'forest', label: t('tacticalProceduralThemeForest') },
  { value: 'swamp', label: t('tacticalProceduralThemeSwamp') },
  { value: 'riverside', label: t('tacticalProceduralThemeRiverside') },
  { value: 'field', label: t('tacticalProceduralThemeField') },
])

function buildPatch(nextSeed: number): Record<string, unknown> {
  const raw = (props.scene || {}) as unknown as Record<string, unknown>
  const existingFlags = (raw.flags && typeof raw.flags === 'object' ? raw.flags : {}) as Record<string, unknown>
  const existingDf = (existingFlags.diceframe && typeof existingFlags.diceframe === 'object'
    ? existingFlags.diceframe
    : {}) as Record<string, unknown>
  const existingMeta = (existingDf.procedural_battlemap && typeof existingDf.procedural_battlemap === 'object'
    ? existingDf.procedural_battlemap
    : {}) as Record<string, unknown>
  const dims = props.scene?.dimensions
  const gridSize = Math.max(1, Number(props.scene?.grid?.size || 100))
  const cols = Math.max(1, Math.round((dims?.width || 1600) / gridSize))
  const rows = Math.max(1, Math.round((dims?.height || 1200) / gridSize))

  const nextMeta: Record<string, unknown> = {
    ...existingMeta,
    version: 1,
    theme: theme.value,
    seed: nextSeed >>> 0,
    width: cols,
    height: rows,
    night: night.value,
  }
  if (genre.value !== 'auto') nextMeta.genre = genre.value as ProceduralMapGenre
  else delete nextMeta.genre

  const env = (props.scene?.environment && typeof props.scene.environment === 'object'
    ? props.scene.environment
    : {}) as Record<string, unknown>

  const placeables = (raw.placeables && typeof raw.placeables === 'object'
    ? raw.placeables
    : {}) as Record<string, unknown>
  const rawLights = (placeables.lights && typeof placeables.lights === 'object'
    ? placeables.lights
    : null) as Record<string, Record<string, unknown>> | null
  const tintColor = genre.value !== 'auto'
    ? skinLightColor(genre.value as ProceduralMapGenre, theme.value)
    : ''
  const nextLights = rawLights && tintColor
    ? Object.fromEntries(
        Object.entries(rawLights).map(([id, light]) => [id, { ...light, color: tintColor }]),
      )
    : undefined

  return {
    background: null,
    environment: {
      ...env,
      darkness: night.value ? Math.max(0.45, Number(env.darkness || 0)) : 0,
    },
    ...(nextLights ? { placeables: { ...placeables, lights: nextLights } } : {}),
    flags: {
      ...existingFlags,
      diceframe: {
        ...existingDf,
        procedural_battlemap: nextMeta,
      },
    },
  }
}

function applyStyle() {
  if (!props.scene || props.busy) return
  emit('apply', buildPatch(seed.value))
}

function rerollSeed() {
  if (!props.scene || props.busy) return
  const next = ((Date.now() ^ Math.floor(Math.random() * 0x7fffffff)) >>> 0) || 1
  seed.value = next
  emit('apply', buildPatch(next))
}
</script>

<template>
  <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3" data-testid="tactical-style-card">
    <div class="flex items-center justify-between gap-2">
      <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
        <Palette class="h-4 w-4 text-[var(--accent-strong)]" aria-hidden="true" />
        <span>{{ t('tacticalStyleCardTitle') }}</span>
      </div>
      <span v-if="spec" class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[10px] font-mono text-[var(--accent-strong)]">
        Splat
      </span>
    </div>

    <p class="text-[11px] leading-relaxed text-[var(--text-muted)]">
      {{ t('tacticalStyleCardHint') }}
    </p>

    <div class="grid grid-cols-2 gap-2">
      <div class="space-y-1">
        <label class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('tacticalStyleGenreLabel') }}</label>
        <DfSelect v-model="genre" :options="genreOptions" size="sm" />
      </div>
      <div class="space-y-1">
        <label class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('tacticalStyleThemeLabel') }}</label>
        <DfSelect v-model="theme" :options="themeOptions" size="sm" />
      </div>
    </div>

    <div class="flex items-center justify-between gap-2">
      <label class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)] cursor-pointer">
        <DfSwitch v-model="night" :label="t('tacticalProceduralNight')" />
        <span>{{ t('tacticalProceduralNight') }}</span>
      </label>
      <DfButton
        size="xs"
        variant="ghost"
        :disabled="!scene || busy"
        :title="t('tacticalStyleReroll')"
        data-testid="tactical-style-reroll"
        @click="rerollSeed"
      >
        <RefreshCw class="h-3.5 w-3.5" aria-hidden="true" />
        <span>{{ t('tacticalStyleReroll') }}</span>
      </DfButton>
    </div>

    <DfButton
      size="xs"
      variant="primary"
      class="w-full"
      :disabled="!scene || busy"
      :loading="busy"
      data-testid="tactical-style-apply"
      @click="applyStyle"
    >
      <Sparkles class="h-3.5 w-3.5" aria-hidden="true" />
      <span>{{ t('tacticalStyleApply') }}</span>
    </DfButton>
  </section>
</template>
