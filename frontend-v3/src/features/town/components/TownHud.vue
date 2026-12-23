<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useTownStore } from '../store'
import { useTownHudHotkeys } from '../composables/useTownHudHotkeys'
import TownHudTopCrest from './TownHudTopCrest.vue'
import TownHudTopRight from './TownHudTopRight.vue'
import TownHudBottomLeft from './TownHudBottomLeft.vue'
import TownHudStageDock from './TownHudStageDock.vue'
import TownHudLoreModal from './TownHudLoreModal.vue'
import TownHudFeedDock from './TownHudFeedDock.vue'

const store = useTownStore()

const displayPopoverOpen = ref(false)
const stageMinimized = ref(false)
const trpgFeedOpen = computed({
  get: () => store.trpgFeedOpen,
  set: (v: boolean) => {
    store.trpgFeedOpen = v
  },
})
let lastAutoOpenedTownId = ''

watch(
  () => store.activeTown?.id,
  (tid) => {
    if (!tid || tid === lastAutoOpenedTownId) return
    lastAutoOpenedTownId = tid
    const sk = store.activeTown?.scenarioKind
    if (sk === 'werewolf' || sk === 'battle_royale' || sk === 'council_vote' || sk === 'relic_hunt') {
      store.trpgFeedOpen = true
      store.sidePanelCollapsed = true
    }
  },
  { immediate: true },
)

useTownHudHotkeys({
  onEscape: () => {
    displayPopoverOpen.value = false
  },
})
</script>

<template>
  <div v-if="store.activeTown" class="tw-rpg-hud" :style="{ '--tw-ui-scale': String(store.uiScale) }">
    <TownHudTopCrest v-model:trpg-feed-open="trpgFeedOpen" />

    <TownHudTopRight
      v-model:display-popover-open="displayPopoverOpen"
      v-model:trpg-feed-open="trpgFeedOpen"
    />

    <TownHudBottomLeft />

    <TownHudStageDock
      v-model:stage-minimized="stageMinimized"
      :shifted="trpgFeedOpen || !store.sidePanelCollapsed"
    />

    <TownHudLoreModal />

    <TownHudFeedDock v-model:trpg-feed-open="trpgFeedOpen" />

    <!-- Toast Notification -->
    <Transition name="tw-toast">
      <div v-if="store.toastMessage" class="tw-toast">
        {{ store.toastMessage }}
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.tw-rpg-hud {
  position: fixed;
  inset: 0;
  pointer-events: none;
  z-index: 30;
}

/* Toast */
.tw-toast {
  position: fixed;
  top: 72px;
  left: 50%;
  transform: translateX(-50%);
  padding: 9px 18px;
  border-radius: 10px;
  background: rgba(16, 21, 32, 0.94);
  border: 1px solid rgba(242, 207, 131, 0.58);
  color: #f8ecd0;
  font-size: 13px;
  font-weight: 700;
  box-shadow: 0 12px 30px rgba(0, 0, 0, 0.55);
  z-index: 80;
}
.tw-toast-enter-active,
.tw-toast-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}
.tw-toast-enter-from,
.tw-toast-leave-to {
  opacity: 0;
  transform: translate(-50%, -8px);
}
</style>
