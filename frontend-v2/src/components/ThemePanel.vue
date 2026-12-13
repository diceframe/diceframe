<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from 'vue'
import { NIcon } from 'naive-ui'
import { CloseOutline, MoonOutline, SunnyOutline } from '@vicons/ionicons5'
import { useTheme, type SkinName } from '@/composables/useTheme'
import { useLocale } from '@/composables/useLocale'
import type { MessageKey } from '@/i18n'

const {
  current,
  skin,
  ornaments,
  effects,
  iconStyle,
  themePanelOpen,
  builtinSkins,
  pluginThemes,
  pluginThemeId,
  apply,
  applySkin,
  setOrnaments,
  setEffects,
  setIconStyle,
  applyPluginTheme,
  clearPluginTheme,
  closeThemePanel,
} = useTheme()

const { t } = useLocale()

const skinMeta: Record<SkinName, { nameKey: MessageKey; descKey: MessageKey }> = {
  midnight: { nameKey: 'appearanceSkinMidnight', descKey: 'appearanceSkinMidnightDesc' },
  royal: { nameKey: 'appearanceSkinRoyal', descKey: 'appearanceSkinRoyalDesc' },
  jade: { nameKey: 'appearanceSkinJade', descKey: 'appearanceSkinJadeDesc' },
  crimson: { nameKey: 'appearanceSkinCrimson', descKey: 'appearanceSkinCrimsonDesc' },
}

const skinCards = computed(() =>
  builtinSkins.map(item => ({
    ...item,
    label: t(skinMeta[item.id].nameKey),
    desc: t(skinMeta[item.id].descKey),
  })),
)

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && themePanelOpen.value) {
    closeThemePanel()
  }
}

function selectBuiltinSkin(id: SkinName) {
  if (pluginThemeId.value) clearPluginTheme()
  applySkin(id)
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <Transition name="df-theme-panel">
    <aside
      v-if="themePanelOpen"
      class="df-theme-panel"
      role="dialog"
      aria-modal="false"
      :aria-label="t('appearancePanelTitle')"
      data-testid="live-theme-panel"
    >
      <header class="df-theme-panel__head">
        <div>
          <h2 class="df-theme-panel__title">{{ t('appearancePanelTitle') }}</h2>
          <p class="df-theme-panel__subtitle">{{ t('appearancePanelSubtitle') }}</p>
        </div>
        <button
          type="button"
          class="df-theme-panel__close"
          data-df-ui="button"
          :aria-label="t('close')"
          @click="closeThemePanel"
        >
          <NIcon size="18"><CloseOutline /></NIcon>
        </button>
      </header>

      <div class="df-theme-panel__body">
        <section class="df-theme-panel__group">
          <span class="df-theme-panel__label">{{ t('appearanceModeLabel') }}</span>
          <div class="df-theme-panel__mode-row" data-pill-group>
            <button
              type="button"
              class="df-theme-panel__mode-btn"
              data-df-ui="button"
              :data-on="current === 'dark' ? '' : undefined"
              :aria-pressed="current === 'dark'"
              @click="apply('dark')"
            >
              <NIcon size="15"><MoonOutline /></NIcon>
              <span>{{ t('appearanceModeDark') }}</span>
            </button>
            <button
              type="button"
              class="df-theme-panel__mode-btn"
              data-df-ui="button"
              :data-on="current === 'light' ? '' : undefined"
              :aria-pressed="current === 'light'"
              @click="apply('light')"
            >
              <NIcon size="15"><SunnyOutline /></NIcon>
              <span>{{ t('appearanceModeLight') }}</span>
            </button>
          </div>
        </section>

        <section class="df-theme-panel__group">
          <span class="df-theme-panel__label">{{ t('appearanceSkinsLabel') }}</span>
          <div class="df-theme-panel__skin-grid">
            <button
              v-for="item in skinCards"
              :key="item.id"
              type="button"
              class="df-theme-panel__skin-card"
              data-df-ui="button"
              :aria-pressed="!pluginThemeId && skin === item.id"
              :data-active="!pluginThemeId && skin === item.id ? 'true' : undefined"
              @click="selectBuiltinSkin(item.id)"
            >
              <span class="df-theme-panel__swatches" aria-hidden="true">
                <i
                  v-for="(swatch, idx) in item.swatches"
                  :key="idx"
                  :style="{ backgroundColor: swatch }"
                />
              </span>
              <strong class="df-theme-panel__skin-name">{{ item.label }}</strong>
              <span class="df-theme-panel__skin-desc">{{ item.desc }}</span>
            </button>
          </div>
        </section>

        <section class="df-theme-panel__group">
          <span class="df-theme-panel__label">{{ t('appearanceIconStyleLabel') }}</span>
          <div class="df-theme-panel__mode-row" data-pill-group role="group" :aria-label="t('appearanceIconStyleLabel')">
            <button
              type="button"
              class="df-theme-panel__mode-btn"
              data-df-ui="button"
              data-testid="icon-style-etched"
              :data-on="iconStyle === 'etched' ? '' : undefined"
              :aria-pressed="iconStyle === 'etched'"
              @click="setIconStyle('etched')"
            >
              <span>{{ t('appearanceIconStyleEtched') }}</span>
            </button>
            <button
              type="button"
              class="df-theme-panel__mode-btn"
              data-df-ui="button"
              data-testid="icon-style-painterly"
              :data-on="iconStyle === 'painterly' ? '' : undefined"
              :aria-pressed="iconStyle === 'painterly'"
              @click="setIconStyle('painterly')"
            >
              <span>{{ t('appearanceIconStylePainterly') }}</span>
            </button>
          </div>
        </section>

        <section class="df-theme-panel__group">
          <span class="df-theme-panel__label">{{ t('appearanceCraftLabel') }}</span>
          <div class="df-theme-panel__toggles">
            <label class="df-theme-panel__toggle-row">
              <span>{{ t('appearanceOrnamentsToggle') }}</span>
              <input
                type="checkbox"
                :checked="ornaments"
                @change="setOrnaments(($event.target as HTMLInputElement).checked)"
              />
            </label>
            <label class="df-theme-panel__toggle-row">
              <span>{{ t('appearanceLowEffectsToggle') }}</span>
              <input
                type="checkbox"
                :checked="effects === 'low'"
                @change="setEffects(($event.target as HTMLInputElement).checked ? 'low' : 'full')"
              />
            </label>
          </div>
        </section>

        <section v-if="pluginThemes.length" class="df-theme-panel__group">
          <div class="df-theme-panel__plugin-head">
            <span class="df-theme-panel__label">{{ t('appearancePluginThemesLabel') }}</span>
            <button
              v-if="pluginThemeId"
              type="button"
              class="df-theme-panel__reset"
              data-df-ui="button"
              @click="clearPluginTheme"
            >
              {{ t('appearanceResetBuiltin') }}
            </button>
          </div>
          <div class="df-theme-panel__plugin-list">
            <button
              v-for="theme in pluginThemes"
              :key="theme.id"
              type="button"
              class="df-theme-panel__plugin-item"
              data-df-ui="button"
              :aria-pressed="pluginThemeId === theme.id"
              :data-active="pluginThemeId === theme.id ? 'true' : undefined"
              @click="applyPluginTheme(theme.id)"
            >
              <strong>{{ theme.name }}</strong>
              <span v-if="theme.description">{{ theme.description }}</span>
            </button>
          </div>
        </section>
      </div>
    </aside>
  </Transition>
</template>

<style scoped>
.df-theme-panel {
  position: fixed;
  top: 64px;
  right: 16px;
  z-index: 2100;
  width: min(320px, calc(100vw - 24px));
  max-height: calc(var(--app-h, 100dvh) - 84px);
  display: flex;
  flex-direction: column;
  border-radius: var(--df-radius-lg);
  border: 1px solid color-mix(in srgb, var(--df-accent) 52%, var(--df-border-soft));
  background: linear-gradient(
    180deg,
    color-mix(in srgb, var(--df-surface-2) 96%, transparent),
    color-mix(in srgb, var(--df-surface-1) 98%, var(--df-canvas))
  );
  box-shadow: var(--df-shadow-strong), 0 0 28px color-mix(in srgb, var(--df-accent) 14%, transparent);
  backdrop-filter: blur(14px);
  overflow: hidden;
}

.df-theme-panel__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  padding: 14px 14px 11px;
  border-bottom: 1px solid var(--df-border-soft);
}

.df-theme-panel__title {
  margin: 0;
  font-family: var(--df-font-title);
  font-size: 16px;
  color: var(--df-accent-strong);
  letter-spacing: 0.03em;
}

.df-theme-panel__subtitle {
  margin: 2px 0 0;
  font-size: 11.5px;
  color: var(--df-text-muted);
}

.df-theme-panel__close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border-radius: var(--df-radius-sm);
  border: 1px solid transparent;
  background: transparent;
  color: var(--df-text-muted);
  cursor: pointer;
}
.df-theme-panel__close:hover {
  color: var(--df-text);
  border-color: var(--df-border-soft);
  background: var(--df-surface-2);
}

.df-theme-panel__body {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 14px;
  overflow-y: auto;
}

.df-theme-panel__group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.df-theme-panel__label {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--df-text-muted);
}

.df-theme-panel__mode-row {
  position: relative;
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 4px;
  padding: 4px;
  border-radius: var(--df-radius-md);
  border: 1px solid var(--df-border-soft);
  background: var(--df-control-bg);
}

.df-theme-panel__mode-btn {
  position: relative;
  z-index: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 32px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: var(--df-text-secondary);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}

.df-theme-panel__mode-btn[aria-pressed="true"] {
  background: color-mix(in srgb, var(--df-accent) 26%, var(--df-surface-3));
  color: var(--df-text);
  box-shadow: inset 0 1px 0 rgba(255, 245, 212, 0.22);
}

.df-theme-panel__skin-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.df-theme-panel__skin-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  padding: 10px;
  border-radius: var(--df-radius-md);
  border: 1px solid var(--df-border-soft);
  background: var(--df-control-bg);
  color: var(--df-text);
  text-align: left;
  cursor: pointer;
  transition: border-color var(--df-dur-quick) var(--df-ease-snap), box-shadow var(--df-dur-quick) var(--df-ease-snap);
}

.df-theme-panel__skin-card:hover {
  border-color: var(--df-accent);
}

.df-theme-panel__skin-card[data-active="true"] {
  border-color: var(--df-accent-strong);
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--df-accent) 42%, transparent), 0 6px 16px rgba(0, 0, 0, 0.24);
}

.df-theme-panel__swatches {
  display: inline-flex;
  gap: 4px;
  margin-bottom: 2px;
}
.df-theme-panel__swatches i {
  width: 12px;
  height: 12px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.26);
}

.df-theme-panel__skin-name {
  font-size: 12.5px;
  font-weight: 700;
}

.df-theme-panel__skin-desc {
  font-size: 10.5px;
  line-height: 1.35;
  color: var(--df-text-muted);
}

.df-theme-panel__toggles {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border-radius: var(--df-radius-md);
  border: 1px solid var(--df-border-soft);
  background: var(--df-control-bg);
}

.df-theme-panel__toggle-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-size: 12.5px;
  color: var(--df-text-secondary);
  cursor: pointer;
}

.df-theme-panel__toggle-row input {
  width: 16px;
  height: 16px;
  accent-color: var(--df-accent);
  cursor: pointer;
}

.df-theme-panel__plugin-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.df-theme-panel__reset {
  border: none;
  background: transparent;
  color: var(--df-interactive-strong);
  font-size: 11.5px;
  cursor: pointer;
}

.df-theme-panel__plugin-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.df-theme-panel__plugin-item {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 8px 10px;
  border-radius: var(--df-radius-sm);
  border: 1px solid var(--df-border-soft);
  background: var(--df-control-bg);
  color: var(--df-text);
  font-size: 12px;
  text-align: left;
  cursor: pointer;
}
.df-theme-panel__plugin-item[data-active="true"] {
  border-color: var(--df-accent-strong);
}
.df-theme-panel__plugin-item span {
  font-size: 11px;
  color: var(--df-text-muted);
}

.df-theme-panel-enter-active,
.df-theme-panel-leave-active {
  transition: transform 240ms var(--df-ease-spring), opacity 180ms ease;
}
.df-theme-panel-enter-from,
.df-theme-panel-leave-to {
  opacity: 0;
  transform: translateX(24px);
}
</style>
