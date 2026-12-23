<script setup lang="ts">
import { computed } from 'vue'
import { useTownStore } from '../store'
import { orderedWardrobeList } from '../composables/townHudHelpers'

const store = useTownStore()

const orderedWardrobe = computed(() =>
  orderedWardrobeList(store.wardrobe, store.activeTown?.themeId || 'qingyun'),
)
</script>

<template>
      <div class="tw-avatar-tray tw-glass-dark">
        <div class="tw-avatar-tray-row">
          <span class="tw-tray-tag">{{ store.copy.v2.avatarSkinLabel }}</span>
          <div class="tw-skin-scroller">
            <button
              v-for="skin in orderedWardrobe"
              :key="skin.id"
              data-df-ui="town"
              class="tw-skin-token"
              :class="{ active: store.avatarSpriteUrl === skin.spriteSheetUrl }"
              :title="skin.label"
              @click="store.updatePlayerProfile({ spriteSheetUrl: skin.spriteSheetUrl, avatarUrl: skin.portraitUrl })"
            >
              <img :src="skin.portraitUrl" :alt="skin.label" />
            </button>
          </div>
        </div>
        <div class="tw-walk-guide">{{ store.copy.v2.avatarWalkGuide }}</div>
      </div>
</template>

<style scoped>
.tw-avatar-tray {
  padding: 7px 12px;
  border-radius: 12px;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.tw-avatar-tray-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.tw-tray-tag {
  font-size: 11px;
  font-weight: 700;
  color: #f2cf83;
  white-space: nowrap;
  flex-shrink: 0;
}

.tw-skin-scroller {
  display: flex;
  align-items: center;
  gap: 6px;
  overflow-x: auto;
  padding: 2px 0;
}

.tw-skin-token {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  padding: 0;
  overflow: hidden;
  border: 2px solid rgba(212, 166, 86, 0.35);
  background: #161d2b;
  flex-shrink: 0;
  cursor: pointer;
  transition: transform 0.14s ease, border-color 0.14s ease;
}
.tw-skin-token:hover {
  transform: scale(1.08);
  border-color: #f2cf83;
}
.tw-skin-token.active {
  border-color: #34d399;
  box-shadow: 0 0 0 2px rgba(52, 211, 153, 0.28);
  transform: scale(1.1);
}
.tw-skin-token img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.tw-walk-guide {
  font-size: 11px;
  color: #a7b4c8;
  letter-spacing: 0.02em;
}

button {
  pointer-events: auto;
}
.tw-avatar-tray {
  pointer-events: auto;
}
</style>
