<script setup lang="ts">
import { computed } from 'vue'
import {
  ChevronLeft,
  ChevronRight,
  Compass,
  HelpCircle,
  Palette,
  PanelLeft,
  PanelRight,
  Scale,
  Shield,
  Users,
} from 'lucide-vue-next'
import { useLocale } from '@/composables/useLocale'
import type { PlayDockSide } from './types'

const props = defineProps<{
  dockSide: PlayDockSide
  characterOpen: boolean
  partyOpen: boolean
  gmOpen: boolean
  sceneOpen: boolean
  isGm: boolean
  gmPendingCount: number
  characterLabel: string
  partyLabel: string
  sceneLabel: string
  gmLabel: string
  showCollapse: boolean
  anyPanelOpen: boolean
}>()

const emit = defineEmits<{
  toggleCharacter: []
  toggleParty: []
  openScene: []
  toggleGm: []
  toggleCollapse: []
  toggleDockSide: []
  openTheme: []
  openHelp: []
}>()

const { t } = useLocale()

const collapseIcon = computed(() => {
  if (props.dockSide === 'left') return props.anyPanelOpen ? ChevronLeft : ChevronRight
  return props.anyPanelOpen ? ChevronRight : ChevronLeft
})

const collapseTitle = computed(() => (props.anyPanelOpen ? t('playRailCollapseTitle') : t('playRailExpandTitle')))
const mirrorTitle = computed(() => (props.dockSide === 'left' ? t('playRailDockRight') : t('playRailDockLeft')))
</script>

<template>
  <nav
    class="df-play-rail"
    :class="`is-${props.dockSide}`"
    :aria-label="t('playRailAriaLabel')"
    data-testid="play-vertical-rail"
  >
    <button
      v-if="props.showCollapse"
      type="button"
      class="df-play-rail__collapse"
      data-df-ui="button"
      :title="collapseTitle"
      :aria-label="collapseTitle"
      @click="emit('toggleCollapse')"
    >
      <component :is="collapseIcon" :size="15" />
    </button>

    <div class="df-play-rail__primary">
      <button
        type="button"
        class="df-play-rail__item"
        :class="{ 'is-active': props.characterOpen }"
        data-df-ui="button"
        data-testid="play-character-toggle"
        :aria-pressed="props.characterOpen"
        :title="props.characterLabel"
        @click="emit('toggleCharacter')"
      >
        <span class="df-play-rail__medallion" aria-hidden="true">
          <Shield :size="15" />
        </span>
        <span class="df-play-rail__label">{{ props.characterLabel }}</span>
      </button>

      <button
        type="button"
        class="df-play-rail__item"
        :class="{ 'is-active': props.partyOpen }"
        data-df-ui="button"
        data-testid="play-party-toggle"
        :aria-pressed="props.partyOpen"
        :title="props.partyLabel"
        @click="emit('toggleParty')"
      >
        <span class="df-play-rail__medallion" aria-hidden="true">
          <Users :size="15" />
        </span>
        <span class="df-play-rail__label">{{ props.partyLabel }}</span>
      </button>

      <button
        type="button"
        class="df-play-rail__item"
        :class="{ 'is-active': props.sceneOpen }"
        data-df-ui="button"
        data-testid="play-scene-toggle"
        :aria-pressed="props.sceneOpen"
        :title="props.sceneLabel"
        @click="emit('openScene')"
      >
        <span class="df-play-rail__medallion" aria-hidden="true">
          <Compass :size="15" />
        </span>
        <span class="df-play-rail__label">{{ props.sceneLabel }}</span>
      </button>

      <button
        v-if="props.isGm"
        type="button"
        class="df-play-rail__item"
        :class="{ 'is-active': props.gmOpen }"
        data-df-ui="button"
        data-testid="play-gm-toggle"
        :aria-expanded="props.gmOpen"
        :aria-pressed="props.gmOpen"
        :title="props.gmLabel"
        @click="emit('toggleGm')"
      >
        <span v-if="props.gmPendingCount" class="df-play-rail__badge">{{ props.gmPendingCount }}</span>
        <span class="df-play-rail__medallion" aria-hidden="true">
          <Scale :size="15" />
        </span>
        <span class="df-play-rail__label">{{ props.gmLabel }}</span>
      </button>
    </div>

    <div class="df-play-rail__footer">
      <button
        type="button"
        class="df-play-rail__item df-play-rail__utility"
        data-df-ui="button"
        data-testid="play-dock-mirror-toggle"
        :title="mirrorTitle"
        :aria-label="mirrorTitle"
        @click="emit('toggleDockSide')"
      >
        <span class="df-play-rail__medallion" aria-hidden="true">
          <PanelRight v-if="props.dockSide === 'left'" :size="14" />
          <PanelLeft v-else :size="14" />
        </span>
        <span class="df-play-rail__label">{{ t('playRailMirrorShort') }}</span>
      </button>

      <button
        type="button"
        class="df-play-rail__item df-play-rail__utility"
        data-df-ui="button"
        :title="t('openAppearancePanel')"
        :aria-label="t('openAppearancePanel')"
        @click="emit('openTheme')"
      >
        <span class="df-play-rail__medallion" aria-hidden="true">
          <Palette :size="14" />
        </span>
        <span class="df-play-rail__label">{{ t('playRailThemeLabel') }}</span>
      </button>

      <button
        type="button"
        class="df-play-rail__item df-play-rail__utility"
        data-df-ui="button"
        :title="t('help')"
        :aria-label="t('help')"
        @click="emit('openHelp')"
      >
        <span class="df-play-rail__medallion" aria-hidden="true">
          <HelpCircle :size="14" />
        </span>
        <span class="df-play-rail__label">{{ t('playRailHelpLabel') }}</span>
      </button>
    </div>
  </nav>
</template>

<style scoped>
.df-play-rail {
  grid-area: rail;
  display: flex;
  flex-direction: column;
  align-items: center;
  width: 64px;
  min-width: 64px;
  height: 100%;
  padding: 8px 5px;
  gap: 6px;
  background: linear-gradient(
    180deg,
    color-mix(in srgb, var(--df-surface-2) 86%, var(--df-canvas)),
    color-mix(in srgb, var(--df-surface-1) 96%, var(--df-canvas))
  );
  border-right: 1px solid var(--df-border-soft);
  z-index: 6;
}

.df-play-rail.is-right {
  border-right: none;
  border-left: 1px solid var(--df-border-soft);
}

.df-play-rail__collapse {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 24px;
  border-radius: 6px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--df-text-muted);
  cursor: pointer;
}
.df-play-rail__collapse:hover {
  color: var(--df-accent-strong);
  border-color: var(--df-border-soft);
  background: var(--df-surface-2);
}

.df-play-rail__primary,
.df-play-rail__footer {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  width: 100%;
}

.df-play-rail__footer {
  margin-top: auto;
  padding-top: 8px;
  border-top: 1px solid var(--df-border-soft);
}

.df-play-rail__item {
  position: relative;
  width: 54px;
  padding: 6px 2px 5px;
  border-radius: 10px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--df-text-muted);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
  cursor: pointer;
  transition:
    background-color var(--df-dur-quick, 180ms) ease,
    border-color var(--df-dur-quick, 180ms) ease,
    color var(--df-dur-quick, 180ms) ease,
    box-shadow var(--df-dur-move, 240ms) ease;
}

.df-play-rail__item:hover {
  color: var(--df-text);
  background: color-mix(in srgb, var(--df-surface-3) 55%, transparent);
}

.df-play-rail__item.is-active {
  color: var(--df-accent-strong);
  border-color: color-mix(in srgb, var(--df-accent) 62%, var(--df-border-soft));
  background: radial-gradient(
    circle at 50% 35%,
    color-mix(in srgb, var(--df-accent) 18%, var(--df-surface-2)),
    color-mix(in srgb, var(--df-surface-1) 92%, transparent)
  );
  box-shadow:
    inset 0 1px 0 rgba(255, 244, 212, 0.18),
    0 0 16px color-mix(in srgb, var(--df-accent) 22%, transparent);
}

.df-play-rail__medallion {
  width: 30px;
  height: 30px;
  border-radius: 999px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1.5px solid color-mix(in srgb, var(--df-accent) 34%, var(--df-border-soft));
  background: radial-gradient(circle at 35% 28%, var(--df-surface-3), var(--df-control-bg) 82%);
  color: var(--df-text-secondary);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.34);
  transition: border-color 160ms ease, color 160ms ease, box-shadow 180ms ease;
}

.df-play-rail__item:hover .df-play-rail__medallion {
  color: var(--df-accent-strong);
  border-color: color-mix(in srgb, var(--df-accent) 60%, var(--df-border-soft));
}

.df-play-rail__item.is-active .df-play-rail__medallion {
  color: var(--df-accent-strong);
  border-color: var(--df-accent-strong);
  box-shadow: 0 0 12px color-mix(in srgb, var(--df-accent) 44%, transparent);
}

.df-play-rail__label {
  max-width: 50px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0.04em;
}

.df-play-rail__badge {
  position: absolute;
  top: 3px;
  right: 4px;
  min-width: 16px;
  height: 16px;
  padding: 0 4px;
  border-radius: 999px;
  background: var(--df-danger-strong);
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 0 8px color-mix(in srgb, var(--df-danger-strong) 65%, transparent);
}

@media (max-width: 800px) {
  .df-play-rail {
    flex-direction: row;
    width: 100%;
    min-width: 0;
    height: auto;
    padding: 5px 8px;
    border-right: none;
    border-left: none;
    border-bottom: 1px solid var(--df-border-soft);
    justify-content: space-between;
    overflow-x: auto;
  }
  .df-play-rail__collapse,
  .df-play-rail__utility {
    display: none;
  }
  .df-play-rail__primary {
    flex-direction: row;
    justify-content: space-around;
    gap: 4px;
  }
  .df-play-rail__footer {
    display: none;
  }
  .df-play-rail__item {
    flex-direction: row;
    width: auto;
    padding: 4px 9px 4px 5px;
    gap: 5px;
    border-radius: 999px;
  }
  .df-play-rail__medallion {
    width: 24px;
    height: 24px;
  }
  .df-play-rail__label {
    max-width: 72px;
    font-size: 11px;
  }
}
</style>
