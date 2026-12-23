<script setup lang="ts">
import { withSpriteCacheBust } from '../../wizard/wizardHelpers'
import { useWizardContext } from '../../wizard/wizardContext'
import TownIcon from '../TownIcon.vue'

const {
  store,
  skinGalleryOpen,
  skinGalleryWorld,
  orderedWardrobe,
  skinGalleryThemes,
  skinGalleryTarget,
  selectedSkinUrl,
  editingNpc,
  filteredWardrobeSkins,
  selectWardrobeSkin,
  skinWorldDisplayName,
} = useWizardContext()
</script>

<template>
  <div
    v-if="skinGalleryOpen"
    class="skin-gallery-backdrop"
    @click.self="skinGalleryOpen = false"
  >
    <div class="tw-card skin-gallery-modal">
      <header class="skin-gallery-head">
        <div>
          <h4>{{ store.copy.v4.skinGalleryTitle }}</h4>
          <p>{{ store.copy.v4.skinGallerySub }}</p>
        </div>
        <button data-df-ui="town" class="town-btn town-btn-sm" @click="skinGalleryOpen = false">
          <TownIcon name="close" :size="14" />
        </button>
      </header>

      <div class="skin-gallery-filters">
        <button
          data-df-ui="town"
          class="cast-tpl-chip"
          :class="{ active: skinGalleryWorld === 'all' }"
          @click="skinGalleryWorld = 'all'"
        >
          {{ store.copy.v4.castTplAllWorlds }} ({{ orderedWardrobe.length }})
        </button>
        <button
          v-for="th in skinGalleryThemes"
          :key="th.id"
          data-df-ui="town"
          class="cast-tpl-chip"
          :class="{ active: skinGalleryWorld === th.id }"
          @click="skinGalleryWorld = th.id"
        >
          {{ store.locale === 'en' ? (th.name_en || th.name) : th.name }}
        </button>
        <button
          data-df-ui="town"
          class="cast-tpl-chip"
          :class="{ active: skinGalleryWorld === 'universal' }"
          @click="skinGalleryWorld = 'universal'"
        >
          {{ store.copy.v4.wizardTemplateUniversalTab }}
        </button>
      </div>

      <div class="skin-gallery-grid town-scroll">
        <button
          v-for="item in filteredWardrobeSkins"
          :key="item.id"
          type="button"
          data-df-ui="town"
          class="skin-gallery-card"
          :class="{
            active:
              (skinGalleryTarget === 'hero' ? selectedSkinUrl : editingNpc?.spriteSheetUrl) ===
              item.spriteSheetUrl,
          }"
          @click="selectWardrobeSkin(item)"
        >
          <img
            v-if="item.portraitUrl"
            :src="withSpriteCacheBust(item.portraitUrl)"
            :alt="item.label"
            class="skin-card-portrait-pip"
          />
          <span
            v-if="
              (skinGalleryTarget === 'hero' ? selectedSkinUrl : editingNpc?.spriteSheetUrl) ===
              item.spriteSheetUrl
            "
            class="skin-card-active-tag"
          >
            {{ store.copy.v4.skinGalleryActiveTag }}
          </span>
          <div class="skin-sprite-stage">
            <div
              class="skin-sprite-preview"
              :style="{ backgroundImage: `url(${withSpriteCacheBust(item.spriteSheetUrl)})` }"
            />
          </div>
          <strong>{{ store.locale === 'en' ? (item.labelEn || item.label) : item.label }}</strong>
          <small>
            {{ store.locale === 'en' ? (item.roleTitleEn || item.roleTitle) : item.roleTitle }}
            · {{ skinWorldDisplayName(item.worldId) }}
          </small>
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cast-tpl-chip {
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment-muted);
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}
.cast-tpl-chip.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
  color: var(--tw-brass-bright);
}
.skin-gallery-backdrop {
  position: fixed;
  inset: 0;
  z-index: 60;
  background: rgba(8, 11, 18, 0.72);
  backdrop-filter: blur(4px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
}

.skin-gallery-modal {
  width: min(880px, 94vw);
  max-height: 86vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding: 0;
}

.skin-gallery-head {
  flex-shrink: 0;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 18px 10px;
  border-bottom: 1px solid var(--tw-border-soft);
}

.skin-gallery-head h4 {
  margin: 0;
  font-size: 16px;
  color: var(--tw-parchment);
}

.skin-gallery-head p {
  margin: 3px 0 0;
  font-size: 12px;
  color: var(--tw-parchment-muted);
}

.skin-gallery-filters {
  flex-shrink: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 10px 18px;
  border-bottom: 1px solid var(--tw-border-soft);
}

.skin-gallery-grid {
  flex: 1 1 auto;
  min-height: 0;
  padding: 14px 18px 20px;
  overflow-y: auto;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(144px, 1fr));
  grid-auto-rows: max-content;
  align-content: start;
  gap: 12px;
}

.skin-gallery-card {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-start;
  gap: 5px;
  height: auto;
  min-height: 156px;
  padding: 12px 10px 12px;
  border-radius: 12px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  cursor: pointer;
  text-align: center;
  transition: transform 0.12s ease, border-color 0.15s ease, background 0.15s ease;
}

.skin-gallery-card:hover {
  transform: translateY(-2px);
  border-color: var(--tw-brass);
  background: rgba(212, 166, 86, 0.12);
}

.skin-gallery-card.active {
  border-color: var(--tw-brass);
  background: rgba(212, 166, 86, 0.18);
  box-shadow: 0 0 0 1px var(--tw-brass);
}

.skin-card-portrait-pip {
  position: absolute;
  top: 6px;
  left: 6px;
  width: 28px;
  height: 28px;
  border-radius: 7px;
  object-fit: cover;
  border: 1px solid var(--tw-brass-dim);
  background: rgba(12, 16, 26, 0.7);
}

.skin-card-active-tag {
  position: absolute;
  top: 6px;
  right: 6px;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10px;
  font-weight: 700;
  background: var(--tw-brass);
  color: #1a1207;
}

.skin-sprite-stage {
  flex-shrink: 0;
  width: 68px;
  height: 82px;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-top: 6px;
  overflow: hidden;
}

.skin-sprite-preview {
  width: 68px;
  height: 82px;
  background-repeat: no-repeat;
  background-size: 409.6px 409.6px;
  background-position: 0px -244.8px;
  image-rendering: pixelated;
}

.skin-gallery-card:hover .skin-sprite-preview {
  background-position-y: -81.6px;
  animation: skinWalkDown 0.72s steps(6) infinite;
}

@keyframes skinWalkDown {
  from {
    background-position-x: 0px;
  }
  to {
    background-position-x: -408px;
  }
}

.skin-gallery-card strong {
  display: block;
  flex-shrink: 0;
  font-size: 13px;
  line-height: 1.4;
  width: 100%;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.skin-gallery-card small {
  display: block;
  flex-shrink: 0;
  font-size: 11px;
  line-height: 1.35;
  color: var(--tw-parchment-muted);
  width: 100%;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
