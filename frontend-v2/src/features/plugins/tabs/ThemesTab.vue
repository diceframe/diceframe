<script setup lang="ts">
import { useLocale } from '@/composables/useLocale'
import type { BuiltinSkin, SkinName } from '@/composables/useTheme'

defineProps<{
  builtinSkins: readonly BuiltinSkin[]
  skin: SkinName
  pluginThemeId: string
  skinNameKeys: Record<SkinName, string>
  skinDescriptionKeys: Record<SkinName, string>
  selectBuiltinSkin: (id: SkinName) => void
}>()

const emit = defineEmits<{ 'browse-themes': [] }>()

const { t } = useLocale()
</script>

<template>
  <section class="theme-plugin-panel builtin-theme-panel">
    <div>
      <h3>{{ t('builtinThemes') }}</h3>
      <p class="muted">{{ t('builtinThemesHelp') }}</p>
    </div>
    <div class="builtin-theme-grid">
      <button
        v-for="item in builtinSkins"
        :key="item.id"
        type="button"
        class="builtin-theme-card"
        :class="{ active: skin === item.id && !pluginThemeId }"
        :aria-pressed="skin === item.id && !pluginThemeId"
        @click="selectBuiltinSkin(item.id)"
      >
        <span class="theme-swatches" aria-hidden="true">
          <i v-for="color in item.swatches" :key="color" :style="{ backgroundColor: color }" />
        </span>
        <strong>{{ t(skinNameKeys[item.id] as never) }}</strong>
        <small>{{ t(skinDescriptionKeys[item.id] as never) }}</small>
      </button>
    </div>
  </section>
  <section class="theme-plugin-panel">
    <div>
      <h3>{{ t('pluginThemes') }}</h3>
      <p class="muted">{{ t('pluginThemesHint') }}</p>
    </div>
    <div>
      <RouterLink to="/settings?section=appearance">{{ t('appearanceTitle') }}</RouterLink>
    </div>
  </section>
  <section class="theme-plugin-panel theme-market-panel">
    <div>
      <h3>{{ t('themeMarketTitle') }}</h3>
      <p class="muted">{{ t('themeMarketHint') }}</p>
    </div>
    <div>
      <button type="button" class="theme-market-cta" data-testid="theme-market-link" @click="emit('browse-themes')">
        {{ t('themeMarketCta') }}
      </button>
    </div>
  </section>
</template>

<style scoped>
.theme-plugin-panel {
  display: grid;
  gap: 14px;
  padding: 16px;
  border: 1px solid var(--df-border-soft);
  border-radius: 8px;
  background: linear-gradient(180deg, var(--df-surface-1), var(--df-surface-2));
}

.builtin-theme-panel {
  margin-bottom: 14px;
}

.builtin-theme-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.builtin-theme-card {
  display: grid;
  gap: 7px;
  min-width: 0;
  padding: 11px;
  text-align: left;
  background: var(--df-control-bg);
  border: 1px solid var(--df-border-soft);
  border-radius: var(--df-radius-md);
  color: var(--df-text);
}

.builtin-theme-card:hover,
.builtin-theme-card.active {
  border-color: var(--df-interactive);
  box-shadow: 0 0 0 2px var(--df-focus);
}

.builtin-theme-card strong {
  color: var(--df-accent-strong);
}

.builtin-theme-card small {
  color: var(--df-text-muted);
  line-height: 1.45;
}

.theme-swatches {
  display: grid;
  grid-template-columns: 1.4fr 1fr 1fr;
  height: 34px;
  overflow: hidden;
  border: 1px solid var(--df-border-soft);
  border-radius: var(--df-radius-sm);
}

.theme-swatches i {
  display: block;
}

.theme-plugin-panel h3 {
  margin: 0;
  color: var(--df-accent-strong);
}

.theme-plugin-panel p {
  margin: 4px 0 0;
}

@media (max-width: 980px) {
  .builtin-theme-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 560px) {
  .builtin-theme-grid {
    grid-template-columns: 1fr;
  }
}

.theme-plugin-panel + .theme-plugin-panel {
  margin-top: 14px;
}

.theme-market-panel {
  border-color: color-mix(in srgb, var(--df-interactive) 34%, var(--df-border-soft));
}

.theme-market-cta {
  min-height: 34px;
  padding: 0 14px;
  border: 1px solid color-mix(in srgb, var(--df-interactive) 45%, var(--df-border-soft));
  border-radius: 8px;
  background: color-mix(in srgb, var(--df-interactive) 9%, var(--df-control-bg));
  color: var(--df-interactive-strong);
  font-size: 13px;
  cursor: pointer;
  transition: border-color .16s ease, background-color .16s ease;
}

.theme-market-cta:hover {
  border-color: var(--df-interactive);
  background: color-mix(in srgb, var(--df-interactive) 16%, var(--df-control-bg));
}
</style>
