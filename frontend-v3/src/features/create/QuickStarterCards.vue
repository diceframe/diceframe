<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, Play, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { catalogApi, gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { RuleSummary, WorldSummary } from '@/api/types'
import { resolveQuickStarters, type ResolvedQuickStarter } from './onboardingCatalog'
import { starterToLaunchPresetIntent, validateLaunchPresetIntent, type LaunchPresetIntent } from './launchPresets'
import { useAppLocale } from '@/lib/i18n'
import { useThemeState } from '@/lib/theme'
import { useGamesStore } from '@/stores/useGamesStore'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  worlds?: WorldSummary[]
  rules?: RuleSummary[]
  autoLoad?: boolean
  showCustomLink?: boolean
  compact?: boolean
  intentOnly?: boolean
}>(), {
  worlds: () => [],
  rules: () => [],
  autoLoad: false,
  showCustomLink: false,
  compact: false,
  intentOnly: false,
})

const emit = defineEmits<{
  'open-custom': []
  'apply-intent': [intent: LaunchPresetIntent]
}>()

const router = useRouter()
const { locale, t } = useAppLocale()
const { resolveCoverUrl } = useThemeState()
const gamesStore = useGamesStore()
const toast = useToastStore()

const loadedWorlds = ref<WorldSummary[]>([])
const loadedRules = ref<RuleSummary[]>([])
const effectiveWorlds = computed(() => (props.worlds.length ? props.worlds : loadedWorlds.value))
const effectiveRules = computed(() => (props.rules.length ? props.rules : loadedRules.value))
const starters = computed(() => resolveQuickStarters(effectiveWorlds.value, effectiveRules.value, locale.value))

let catalogRequestSeq = 0

function loadStarterCatalog() {
  if (!props.autoLoad || (props.worlds.length && props.rules.length)) return
  const requestSeq = ++catalogRequestSeq
  const requestLocale = locale.value
  void Promise.allSettled([
    catalogApi.worlds(),
    catalogApi.rules(),
  ]).then(([worldsResult, rulesResult]) => {
    if (requestSeq !== catalogRequestSeq || requestLocale !== locale.value) return
    if (worldsResult.status === 'fulfilled') {
      loadedWorlds.value = worldsResult.value.templates || worldsResult.value.worlds || []
    }
    if (rulesResult.status === 'fulfilled') {
      loadedRules.value = rulesResult.value.rules || []
    }
  })
}

onMounted(loadStarterCatalog)
watch(locale, loadStarterCatalog)
const activeId = ref('')
const heroName = ref('')
const launching = ref(false)

const activeStarter = computed<ResolvedQuickStarter | null>(
  () => starters.value.find(item => item.id === activeId.value) || null,
)

function selectStarter(item: ResolvedQuickStarter) {
  if (activeId.value === item.id) {
    activeId.value = ''
    return
  }
  activeId.value = item.id
  heroName.value = t(item.defaultHeroKey)
}

async function launchStarter() {
  const item = activeStarter.value
  if (!item || launching.value) return
  const chosenName = heroName.value.trim() || t(item.defaultHeroKey)
  if (props.intentOnly) {
    const validated = validateLaunchPresetIntent(starterToLaunchPresetIntent(item, chosenName))
    if (!validated.ok) return
    emit('apply-intent', validated.intent)
    activeId.value = ''
    return
  }
  launching.value = true
  try {
    const res = await gamesApi.create({
      game_name: item.worldName,
      world_id: item.worldId,
      world_name: item.worldName,
      rule_id: item.ruleId,
      language: locale.value,
      difficulty: 'standard',
      narrative_perspective: 'immersive',
      story_mode: 'dialogue',
      lorebook_policy: 'world_default',
      players: [{ character_name: chosenName }],
    })
    if (res.ok === false) throw new Error(res.error || t('requestFailed'))
    await gamesStore.load()
    const gk = String(res.game_key || '')
    if (gk) {
      gamesStore.selectGame(gk)
      await router.push({ name: 'play', query: { game: gk } })
    } else {
      await router.push('/overview')
    }
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    launching.value = false
  }
}
</script>

<template>
  <section
    v-if="starters.length"
    data-testid="quick-starter-cards"
    class="rounded-2xl border border-[var(--accent-border)]/75 bg-[var(--bg-surface-1)] p-4 sm:p-5 space-y-3.5"
  >
    <div class="flex flex-wrap items-start justify-between gap-2">
      <div class="space-y-0.5">
        <h3 class="text-sm font-bold text-[var(--text-primary)] inline-flex items-center gap-1.5">
          <Sparkles class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('quickStarterTitle') }}</span>
        </h3>
        <p class="text-xs text-[var(--text-muted)]">{{ t('quickStarterSubtitle') }}</p>
      </div>
      <DfButton v-if="showCustomLink" size="xs" variant="ghost" @click="emit('open-custom')">
        <span>{{ t('quickStarterSwitchCustom') }}</span>
        <ArrowRight class="h-3.5 w-3.5" />
      </DfButton>
    </div>

    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3" :class="compact ? '' : 'lg:grid-cols-4'">
      <button
        v-for="item in starters"
        :key="item.id"
        type="button"
        class="df-on-media group relative rounded-xl overflow-hidden border min-h-[118px] p-3.5 text-left flex flex-col justify-between transition-all cursor-pointer"
        :class="activeId === item.id ? 'border-[var(--accent-strong)] ring-2 ring-[var(--accent-soft)]' : 'border-[var(--border-subtle)] hover:border-[var(--accent-border)]'"
        @click="selectStarter(item)"
      >
        <div
          class="pointer-events-none absolute inset-0 bg-cover bg-center opacity-55 transition-transform duration-500 group-hover:scale-105"
          :style="{ backgroundImage: `url('${resolveCoverUrl(null, item.ruleId)}')` }"
        />
        <div
          class="pointer-events-none absolute inset-0"
          style="background: var(--starter-card-scrim);"
        />
        <div class="relative z-10 flex items-center justify-between gap-2">
          <span class="px-2 py-0.5 rounded-full bg-black/55 border border-white/15 text-[10px] font-semibold text-amber-200">
            {{ t(item.badgeKey) }}
          </span>
        </div>
        <div class="relative z-10 space-y-1 mt-3">
          <strong class="df-display block text-sm font-bold text-white">{{ t(item.titleKey) }}</strong>
          <p class="text-[11px] text-slate-200/85 line-clamp-2 leading-snug">{{ t(item.taglineKey) }}</p>
        </div>
      </button>
    </div>

    <div
      v-if="activeStarter"
      class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/35 p-3.5 flex flex-col sm:flex-row sm:items-end gap-3"
    >
      <div class="flex-1 space-y-1">
        <label class="text-xs font-medium text-[var(--text-secondary)]">
          {{ t('quickStarterHeroLabel', { title: t(activeStarter.titleKey) }) }}
        </label>
        <DfInput
          v-model="heroName"
          :placeholder="t(activeStarter.defaultHeroKey)"
          @keydown.enter.prevent="launchStarter"
        />
      </div>
      <DfButton
        size="md"
        variant="primary"
        :loading="launching"
        :data-testid="intentOnly ? 'quick-starter-apply-btn' : 'quick-starter-launch-btn'"
        @click="launchStarter"
      >
        <Play class="h-4 w-4" />
        <span>{{ intentOnly ? t('quickStarterApplyIntentBtn') : t('quickStarterLaunchBtn') }}</span>
      </DfButton>
    </div>
  </section>
</template>
