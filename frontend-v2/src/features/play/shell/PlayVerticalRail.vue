<script setup lang="ts">
import { computed } from 'vue'
import { BookOpen, ChevronLeft, ChevronRight, PanelLeft, PanelRight, SlidersHorizontal, UserRound } from 'lucide-vue-next'
import { useLocale } from '@/composables/useLocale'
import MedallionIcon from '@/components/ui/MedallionIcon.vue'
import type { PlayDockSide } from './types'

export type PlayRailWorkspaceTarget = 'characters' | 'content' | 'management'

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
  showWorkspaceNav?: boolean
}>()

const emit = defineEmits<{
  toggleCharacter: []
  toggleParty: []
  openScene: []
  toggleGm: []
  toggleCollapse: []
  toggleDockSide: []
  navigateWorkspace: [target: PlayRailWorkspaceTarget]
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
          <MedallionIcon name="character" :size="36" :active="props.characterOpen" />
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
          <MedallionIcon name="party" :size="36" :active="props.partyOpen" />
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
          <MedallionIcon name="scene" :size="36" :active="props.sceneOpen" />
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
          <MedallionIcon name="gm" :size="36" :active="props.gmOpen" />
        </span>
        <span class="df-play-rail__label">{{ props.gmLabel }}</span>
      </button>
    </div>

    <div class="df-play-rail__footer">
      <div v-if="props.showWorkspaceNav" class="df-play-rail__shortcuts">
        <button
          type="button"
          class="df-play-rail__item df-play-rail__utility df-play-rail__shortcut"
          data-df-ui="button"
          data-testid="play-rail-nav-characters"
          :title="t('navCharacters')"
          :aria-label="t('navCharacters')"
          @click="emit('navigateWorkspace', 'characters')"
        >
          <span class="df-play-rail__medallion df-play-rail__medallion--shortcut" aria-hidden="true">
            <UserRound :size="14" />
          </span>
          <span class="df-play-rail__label">{{ t('navCharacters') }}</span>
        </button>

        <button
          type="button"
          class="df-play-rail__item df-play-rail__utility df-play-rail__shortcut"
          data-df-ui="button"
          data-testid="play-rail-nav-content"
          :title="t('navContent')"
          :aria-label="t('navContent')"
          @click="emit('navigateWorkspace', 'content')"
        >
          <span class="df-play-rail__medallion df-play-rail__medallion--shortcut" aria-hidden="true">
            <BookOpen :size="14" />
          </span>
          <span class="df-play-rail__label">{{ t('navContent') }}</span>
        </button>

        <button
          type="button"
          class="df-play-rail__item df-play-rail__utility df-play-rail__shortcut"
          data-df-ui="button"
          data-testid="play-rail-nav-management"
          :title="t('navManagement')"
          :aria-label="t('navManagement')"
          @click="emit('navigateWorkspace', 'management')"
        >
          <span class="df-play-rail__medallion df-play-rail__medallion--shortcut" aria-hidden="true">
            <SlidersHorizontal :size="14" />
          </span>
          <span class="df-play-rail__label">{{ t('navManagement') }}</span>
        </button>
      </div>

      <button
        type="button"
        class="df-play-rail__item df-play-rail__utility"
        data-df-ui="button"
        data-testid="play-dock-mirror-toggle"
        :title="mirrorTitle"
        :aria-label="mirrorTitle"
        @click="emit('toggleDockSide')"
      >
        <span class="df-play-rail__medallion df-play-rail__medallion--utility" aria-hidden="true">
          <PanelRight v-if="props.dockSide === 'left'" :size="15" />
          <PanelLeft v-else :size="15" />
        </span>
        <span class="df-play-rail__label">{{ t('playRailMirrorShort') }}</span>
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
  width: 72px;
  min-width: 72px;
  height: 100%;
  padding: 10px 4px 12px;
  gap: 8px;
  overflow-y: auto;
  scrollbar-width: none;
  background: linear-gradient(
    180deg,
    color-mix(in srgb, var(--df-surface-2) 90%, var(--df-canvas)),
    color-mix(in srgb, var(--df-surface-1) 96%, var(--df-canvas))
  );
  border-right: 1px solid var(--df-border-soft);
  z-index: 6;
}
.df-play-rail::-webkit-scrollbar {
  display: none;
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
  gap: 8px;
  width: 100%;
}

.df-play-rail__footer {
  margin-top: auto;
  padding-top: 8px;
  gap: 6px;
  border-top: 1px solid var(--df-border-soft);
}

.df-play-rail__shortcuts {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  width: 100%;
  padding-bottom: 6px;
  border-bottom: 1px solid color-mix(in srgb, var(--df-border-soft) 72%, transparent);
}

.df-play-rail__shortcut {
  padding: 3px 2px;
  gap: 3px;
}

.df-play-rail__medallion--shortcut {
  width: 28px;
  height: 28px;
  border: 1px solid color-mix(in srgb, var(--df-border-soft) 90%, transparent);
  background: color-mix(in srgb, var(--df-surface-2) 72%, transparent);
}

.df-play-rail__shortcut:hover .df-play-rail__medallion--shortcut {
  border-color: color-mix(in srgb, var(--df-accent) 56%, var(--df-border-soft));
  color: var(--df-accent-strong);
}

.df-play-rail__item {
  position: relative;
  width: 62px;
  padding: 5px 2px 4px;
  border-radius: 10px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--df-text-muted);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  transition: color 0.16s ease, border-color 0.16s ease, background 0.16s ease, transform 0.16s ease;
}

.df-play-rail__item:hover {
  color: var(--df-text);
  background: color-mix(in srgb, var(--df-surface-2) 68%, transparent);
}

.df-play-rail__item:hover .df-play-rail__medallion {
  transform: scale(1.06);
  filter: drop-shadow(0 0 8px color-mix(in srgb, var(--df-accent) 44%, transparent));
}

.df-play-rail__item.is-active {
  color: var(--df-accent-strong);
  border-color: color-mix(in srgb, var(--df-accent) 52%, transparent);
  background: linear-gradient(
    180deg,
    color-mix(in srgb, var(--df-accent) 18%, var(--df-surface-2)),
    color-mix(in srgb, var(--df-accent) 7%, var(--df-surface-1))
  );
  box-shadow: inset 0 1px 0 rgba(255, 240, 200, 0.18);
}

.df-play-rail__item.is-active::before {
  content: '';
  position: absolute;
  top: 9px;
  bottom: 9px;
  left: -5px;
  width: 3px;
  border-radius: 0 3px 3px 0;
  background: var(--df-accent-strong);
  box-shadow: 0 0 8px color-mix(in srgb, var(--df-accent) 70%, transparent);
}

.df-play-rail.is-right .df-play-rail__item.is-active::before {
  left: auto;
  right: -5px;
  border-radius: 3px 0 0 3px;
}

.df-play-rail__medallion {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: transform 0.18s ease, filter 0.18s ease, box-shadow 0.18s ease;
}

.df-play-rail__medallion-img {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  object-fit: cover;
  display: block;
  box-shadow: 0 3px 8px rgba(0, 0, 0, 0.42);
}

.df-play-rail__item.is-active .df-play-rail__medallion {
  filter: drop-shadow(0 0 10px color-mix(in srgb, var(--df-accent) 62%, transparent));
}

.df-play-rail__medallion--utility {
  width: 32px;
  height: 32px;
  border: 1px solid color-mix(in srgb, var(--df-accent) 36%, var(--df-border-soft));
  background: radial-gradient(circle at 32% 28%, var(--df-surface-3), var(--df-surface-1));
}

.df-play-rail__label {
  font-size: 10.5px;
  line-height: 1.1;
  font-weight: 600;
  letter-spacing: 0.02em;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.df-play-rail__badge {
  position: absolute;
  top: 2px;
  right: 4px;
  min-width: 16px;
  height: 16px;
  padding: 0 4px;
  border-radius: 999px;
  background: var(--df-accent);
  color: var(--df-on-accent);
  font-size: 10px;
  font-weight: 800;
  display: grid;
  place-items: center;
  z-index: 2;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.45);
}

@media (max-width: 800px) {
  .df-play-rail {
    position: fixed;
    left: 0;
    right: 0;
    bottom: 0;
    width: 100%;
    min-width: 0;
    height: calc(58px + env(safe-area-inset-bottom));
    padding: 4px 8px calc(4px + env(safe-area-inset-bottom));
    flex-direction: row;
    justify-content: space-around;
    border-right: none;
    border-left: none;
    border-top: 1px solid var(--df-border-soft);
    z-index: 48;
  }
  .df-play-rail__collapse,
  .df-play-rail__footer {
    display: none;
  }
  .df-play-rail__primary {
    flex-direction: row;
    justify-content: space-around;
    gap: 4px;
  }
  .df-play-rail__item {
    flex: 1 1 0;
    width: auto;
    max-width: 78px;
    padding: 3px 2px;
    gap: 2px;
  }
  .df-play-rail__item.is-active::before {
    top: -4px;
    bottom: auto;
    left: 16px;
    right: 16px;
    width: auto;
    height: 3px;
    border-radius: 0 0 3px 3px;
  }
  .df-play-rail__medallion,
  .df-play-rail__medallion-img {
    width: 28px;
    height: 28px;
  }
}
</style>
