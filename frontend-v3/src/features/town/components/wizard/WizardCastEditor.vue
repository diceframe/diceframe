<script setup lang="ts">
import { withSpriteCacheBust } from '../../wizard/wizardHelpers'
import { useWizardContext } from '../../wizard/wizardContext'
import TownIcon from '../TownIcon.vue'
import WizardCastTemplatePicker from './WizardCastTemplatePicker.vue'

const {
  store,
  editingNpc,
  npcCanvas,
  showNpcTemplatePicker,
  removeNpcFromCast,
  openSkinGallery,
  uploadingNpcPortrait,
  handleNpcPortraitUpload,
  generatingArt,
  handleAiGenNpcPortrait,
  uploadingNpcSprite,
  handleNpcSpriteUpload,
  handleAiGenNpcSprite21,
  copyNpcSprite21Prompt,
  activeNpcArtExtra,
  orderedWardrobe,
} = useWizardContext()
</script>

<template>
  <div v-if="editingNpc" class="cast-editor-card">
    <div class="cast-editor-head">
      <strong>{{ store.copy.v4.castEditTitle }} · {{ editingNpc.name }}</strong>
      <div class="cast-editor-head-actions">
        <button
          data-df-ui="town"
          class="town-btn town-btn-sm"
          :class="{ 'town-btn-brass': showNpcTemplatePicker }"
          @click="showNpcTemplatePicker = !showNpcTemplatePicker"
        >
          <TownIcon name="book" :size="12" />
          <span>{{ store.copy.v4.castPickTemplateBtn }}</span>
        </button>
        <button data-df-ui="town" class="town-btn town-btn-sm town-btn-danger" @click="removeNpcFromCast(editingNpc.id)">
          <span>{{ store.copy.v4.castDeleteBtn }}</span>
        </button>
      </div>
    </div>

    <!-- Inline Character Template Picker (Preset Residents + DF Character Cards) -->
    <WizardCastTemplatePicker />

    <div class="cast-avatar-bar">
      <img v-if="editingNpc.avatarUrl" :src="withSpriteCacheBust(editingNpc.avatarUrl)" :alt="editingNpc.name" class="cast-ava-lg" />
      <div v-else class="cast-ava-lg fallback">{{ editingNpc.name.slice(0, 1) }}</div>
      <button
        type="button"
        class="cast-walk-btn"
        :title="store.copy.v4.skinGalleryTitle"
        @click="openSkinGallery('npc')"
      >
        <canvas ref="npcCanvas" width="84" height="92" class="cast-walk-canvas" />
      </button>
      <div class="cast-upload-grid">
        <label class="town-btn town-btn-sm town-btn-brass">
          <span>{{ store.copy.v4.customUploadPortraitBtn }}</span>
          <input type="file" accept="image/png,image/jpeg,image/webp" hidden :disabled="uploadingNpcPortrait" @change="handleNpcPortraitUpload" />
        </label>
        <button
          data-df-ui="town"
          class="town-btn town-btn-sm town-btn-brass"
          :disabled="generatingArt"
          @click="handleAiGenNpcPortrait"
        >
          <TownIcon name="sparkles" :size="11" />
          <span>{{ generatingArt ? '...' : store.copy.v4.aiGenPortraitBtn }}</span>
        </button>
        <label class="town-btn town-btn-sm town-btn-indigo">
          <span>{{ store.copy.v4.customUploadSpriteBtn }}</span>
          <input type="file" accept="image/png,image/jpeg,image/webp" hidden :disabled="uploadingNpcSprite" @change="handleNpcSpriteUpload" />
        </label>
        <button
          data-df-ui="town"
          class="town-btn town-btn-sm town-btn-indigo"
          :disabled="generatingArt"
          @click="handleAiGenNpcSprite21"
        >
          <TownIcon name="sparkles" :size="11" />
          <span>{{ generatingArt ? '...' : store.copy.v4.aiGenSprite21Btn }}</span>
        </button>
        <button
          data-df-ui="town"
          class="town-btn town-btn-sm"
          @click="copyNpcSprite21Prompt"
        >
          <span>{{ store.copy.v4.copySpritePromptBtn }}</span>
        </button>
        <a
          href="/shared-assets/town-assets/worlds/templates/reference-21frame.png"
          download="diceframe-21frame-template.png"
          class="town-btn town-btn-sm"
        >
          <span>{{ store.copy.v4.downloadTemplate21Btn }}</span>
        </a>
      </div>
    </div>

    <label class="strip-field">
      <span>{{ store.copy.v4.artExtraPromptLabel }}</span>
      <input
        v-model="activeNpcArtExtra"
        type="text"
        class="art-extra-input"
        :placeholder="store.copy.v4.artExtraPromptPlaceholder"
      />
    </label>

    <div class="strip-field">
      <span>{{ store.copy.v4.castSpriteLabel }}</span>
      <div class="mini-skin-strip">
        <button
          v-for="w in orderedWardrobe"
          :key="w.id"
          data-df-ui="town"
          class="mini-skin-btn"
          :class="{ active: editingNpc.spriteSheetUrl === w.spriteSheetUrl }"
          :title="w.label"
          @click="editingNpc.spriteSheetUrl = w.spriteSheetUrl; editingNpc.avatarUrl = w.portraitUrl"
        >
          <img :src="w.portraitUrl" :alt="w.label" />
        </button>
      </div>
    </div>

    <div class="compact-strip">
      <label class="strip-field">
        <span>{{ store.copy.v4.castNameLabel }}</span>
        <input v-model="editingNpc.name" type="text" />
      </label>
      <label class="strip-field">
        <span>{{ store.copy.v4.castRoleLabel }}</span>
        <input v-model="editingNpc.roleTitle" type="text" />
      </label>
    </div>

    <label class="strip-field">
      <span>{{ store.copy.v4.castPersonaLabel }}</span>
      <textarea v-model="editingNpc.personality" rows="2" />
    </label>

    <label class="strip-field">
      <span>{{ store.copy.v4.castGreetingLabel }}</span>
      <input v-model="editingNpc.greeting" type="text" />
    </label>
  </div>
</template>

<style scoped>
.art-extra-input {
  width: 100%;
  margin-top: 6px;
  padding: 6px 9px !important;
  font-size: 11.5px !important;
}
.compact-strip {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.strip-field,
.section-block {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.strip-field > span,
.block-label {
  font-size: 12px;
  font-weight: 700;
  color: var(--tw-parchment-muted);
}
.inline-row {
  display: flex;
  gap: 8px;
}
.inline-row input {
  flex: 1;
}
.chip-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.cast-editor-card {
  padding: 13px;
  border-radius: 12px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.cast-editor-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.cast-editor-head-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}
.cast-avatar-bar {
  display: flex;
  align-items: center;
  gap: 10px;
}
.cast-ava-lg {
  width: 64px;
  height: 64px;
  border-radius: 12px;
  object-fit: cover;
  border: 2px solid var(--tw-brass-dim);
  flex-shrink: 0;
}
.cast-ava-lg.fallback {
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 24px;
  font-weight: 800;
  background: var(--tw-brass-faint);
}
.cast-walk-canvas {
  width: 76px;
  height: 84px;
  border-radius: 10px;
  background: radial-gradient(circle at 50% 45%, var(--tw-brass-faint), transparent 72%);
  border: 1px solid var(--tw-brass-dim);
  image-rendering: pixelated;
  flex-shrink: 0;
}
.cast-upload-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 7px;
  flex: 1;
  min-width: 0;
}
.cast-upload-grid .town-btn {
  width: 100%;
  padding: 0 8px !important;
  font-size: 11px;
}
.cast-template-link {
  grid-column: 1 / -1;
}
.mini-skin-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.mini-skin-btn {
  padding: 2px;
  border-radius: 8px;
  border: 1.5px solid var(--tw-brass-dim);
  background: transparent;
  cursor: pointer;
}
.mini-skin-btn.active {
  border-color: var(--tw-brass-bright);
  box-shadow: 0 0 0 2px var(--tw-brass-faint);
}
.mini-skin-btn img {
  width: 34px;
  height: 34px;
  border-radius: 6px;
  object-fit: cover;
  display: block;
}
.cast-walk-btn {
  padding: 0;
  border: 1px solid transparent;
  background: transparent;
  border-radius: 10px;
  cursor: pointer;
  transition: border-color 0.15s ease, background 0.15s ease;
}

.cast-walk-btn:hover {
  border-color: var(--tw-brass);
  background: rgba(212, 166, 86, 0.1);
}
@media (max-width: 880px) {
  .compact-strip {
    grid-template-columns: 1fr;
  }
}
</style>
