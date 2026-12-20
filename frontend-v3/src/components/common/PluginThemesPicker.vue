<script setup lang="ts">
import { computed } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import { isV3CompatibleTheme, type PluginThemeEntry, useThemeState } from '@/lib/theme'

const props = withDefaults(defineProps<{
  themes: PluginThemeEntry[]
  variant?: 'pills' | 'cards'
  showHeading?: boolean
}>(), {
  variant: 'pills',
  showHeading: false,
})

const { t } = useAppLocale()
const { pluginThemeId, pluginThemeError, applyPluginTheme, clearPluginTheme } = useThemeState()

const v3Themes = computed(() => props.themes.filter(pt => isV3CompatibleTheme(pt)))
const legacyV2Themes = computed(() => props.themes.filter(pt => !isV3CompatibleTheme(pt)))

function toggleTheme(id: string) {
  if (pluginThemeId.value === id) clearPluginTheme()
  else applyPluginTheme(id)
}
</script>

<template>
  <div v-if="themes.length" class="space-y-2.5">
    <div v-if="showHeading" class="flex items-center justify-between gap-2">
      <h3 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('pluginThemes') }}</h3>
      <DfButton v-if="pluginThemeId" size="xs" variant="ghost" @click="clearPluginTheme">{{ t('reset') }}</DfButton>
    </div>

    <div v-if="v3Themes.length && variant === 'pills'" class="flex flex-wrap gap-2">
      <button
        v-for="pt in v3Themes"
        :key="pt.id"
        type="button"
        class="px-3 py-1.5 rounded-lg border text-xs cursor-pointer transition-colors"
        :class="pluginThemeId === pt.id
          ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-primary)] hover:border-[var(--border-strong)]'"
        @click="toggleTheme(pt.id)"
      >
        {{ pt.name || pt.title || pt.id }}
      </button>
    </div>

    <div v-else-if="v3Themes.length" class="grid grid-cols-1 sm:grid-cols-3 gap-3">
      <button
        v-for="th in v3Themes"
        :key="th.id"
        type="button"
        class="rounded-xl border p-3.5 text-left text-xs transition-colors cursor-pointer"
        :class="pluginThemeId === th.id
          ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/45 ring-2 ring-[var(--accent-soft)]'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--accent-border)]'"
        @click="toggleTheme(th.id)"
      >
        <strong class="block text-[var(--text-primary)]">{{ th.name || th.title || th.id }}</strong>
        <span class="text-[var(--text-muted)]">{{ th.description || th.plugin_id }}</span>
      </button>
    </div>

    <div v-if="legacyV2Themes.length" class="space-y-2">
      <div v-if="variant === 'pills'" class="flex flex-wrap gap-2">
        <button
          v-for="pt in legacyV2Themes"
          :key="pt.id"
          type="button"
          disabled
          :title="t('pluginThemeV2IncompatibleHint')"
          class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 text-xs text-[var(--text-muted)] opacity-65 cursor-not-allowed"
        >
          <span>{{ pt.name || pt.title || pt.id }}</span>
          <span class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-1)] text-[10px] font-medium">{{ t('pluginThemeV2OnlyBadge') }}</span>
        </button>
      </div>
      <div v-else class="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div
          v-for="th in legacyV2Themes"
          :key="th.id"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/60 p-3.5 text-left text-xs opacity-65 cursor-not-allowed space-y-1"
        >
          <div class="flex items-center justify-between gap-2">
            <strong class="text-[var(--text-secondary)] truncate">{{ th.name || th.title || th.id }}</strong>
            <span class="shrink-0 px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[10px] font-medium text-[var(--text-muted)]">{{ t('pluginThemeV2OnlyBadge') }}</span>
          </div>
          <span class="block text-[var(--text-muted)] line-clamp-2">{{ th.description || th.plugin_id }}</span>
        </div>
      </div>
      <p class="text-[11px] text-[var(--text-muted)]">{{ t('pluginThemeV2IncompatibleHint') }}</p>
    </div>

    <p v-if="pluginThemeError" class="text-xs text-[var(--danger)]">{{ t(pluginThemeError) }}</p>
  </div>
</template>
