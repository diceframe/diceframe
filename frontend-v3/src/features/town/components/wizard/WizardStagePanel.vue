<script setup lang="ts">
import type { PlayerOrigin } from '../../types'
import { origins, skillList } from '../../wizard/wizardConstants'
import { withSpriteCacheBust } from '../../wizard/wizardHelpers'
import { useWizardContext } from '../../wizard/wizardContext'
import TownIcon from '../TownIcon.vue'

const {
  store,
  liveHd2dPreviewUrl,
  townName,
  activeThemeObj,
  seed,
  scenarioKind,
  hd2dTopology,
  customScenarioTitle,
  playerAvatarUrl,
  playerName,
  uploadingHeroPortrait,
  handleHeroPortraitUpload,
  generatingArt,
  handleAiGenHeroPortrait,
  useTokenMode,
  cycleHeroSkin,
  heroCanvas,
  orderedWardrobe,
  openSkinGallery,
  heroArtExtra,
  handleHeroSpriteUpload,
  uploadingHeroSprite,
  handleAiGenHeroSprite21,
  copySprite21Prompt,
  origin,
  selectOrigin,
  avatarStats,
  setStat,
  randomizeSpark,
  submitting,
  submitCreate,
} = useWizardContext()
</script>

<template>
  <aside class="folio-stage">
    <div class="stage-postcard">
      <img
        :src="liveHd2dPreviewUrl"
        :alt="townName"
        class="stage-postcard-img"
      />
      <div class="stage-postcard-veil" />
      <div class="stage-postcard-top">
        <span class="stage-seal">{{ store.copy.v4.scenarioKinds[scenarioKind].title }}</span>
        <span class="stage-seed-tag">{{ seed }}</span>
      </div>
      <div class="stage-postcard-bottom">
        <h2>{{ townName || activeThemeObj?.name }}</h2>
        <p>
          {{ store.copy.v4.hd2dTopologies[hd2dTopology]?.label || hd2dTopology }} ·
          {{
            customScenarioTitle ||
            (scenarioKind === (activeThemeObj?.defaultScenarioKind || 'mystery')
              ? (activeThemeObj?.scenarioTitle || activeThemeObj?.subtitle)
              : store.copy.v4.scenarioKinds[scenarioKind].title)
          }}
        </p>
      </div>
    </div>

    <!-- Live Customizable Hero Stage (Compact Layout: Portrait Token Mode + AI ArtGen + Collapsible 21-Frame) -->
    <div class="stage-hero-box">
      <div class="hero-top-flex">
        <div class="hero-portrait-col">
          <img v-if="playerAvatarUrl" :src="withSpriteCacheBust(playerAvatarUrl)" :alt="playerName" class="hero-portrait-img" />
          <div class="hero-btn-stack">
            <label class="town-btn town-btn-sm hero-upload-mini">
              <span>{{ store.copy.v4.customUploadPortraitBtn }}</span>
              <input type="file" accept="image/png,image/jpeg,image/webp" hidden :disabled="uploadingHeroPortrait" @change="handleHeroPortraitUpload" />
            </label>
            <button
              data-df-ui="town"
              class="town-btn town-btn-sm town-btn-brass hero-upload-mini"
              :disabled="generatingArt"
              @click="handleAiGenHeroPortrait"
            >
              <TownIcon name="sparkles" :size="11" />
              <span>{{ generatingArt ? '...' : store.copy.v4.aiGenPortraitBtn }}</span>
            </button>
          </div>
        </div>
        <div class="hero-walk-col">
          <div v-if="useTokenMode && playerAvatarUrl" class="hero-token-preview">
            <div class="token-medallion">
              <img :src="withSpriteCacheBust(playerAvatarUrl)" :alt="playerName" />
            </div>
            <div class="token-pedestal" />
          </div>
          <template v-else>
            <div class="hero-stage-row">
              <button data-df-ui="town" class="town-btn town-btn-icon" @click="cycleHeroSkin(-1)">&lt;</button>
              <canvas ref="heroCanvas" width="130" height="128" class="hero-canvas" />
              <button data-df-ui="town" class="town-btn town-btn-icon" @click="cycleHeroSkin(1)">&gt;</button>
            </div>
            <button
              v-if="orderedWardrobe.length > 0"
              data-df-ui="town"
              class="town-btn town-btn-sm hero-browse-skins-btn"
              @click="openSkinGallery('hero')"
            >
              <TownIcon name="users" :size="12" />
              <span>{{ store.copy.v4.browseAllSkinsBtn(orderedWardrobe.length) }}</span>
            </button>
          </template>
        </div>
      </div>

      <label class="token-mode-check">
        <input v-model="useTokenMode" type="checkbox" />
        <span>{{ store.copy.v4.tokenModeLabel }}</span>
      </label>

      <details class="advanced-sprite-box">
        <summary>{{ store.copy.v4.advancedSpriteToggle }}</summary>
        <input
          v-model="heroArtExtra"
          type="text"
          class="art-extra-input"
          :placeholder="store.copy.v4.artExtraPromptPlaceholder"
        />
        <div class="advanced-sprite-actions">
          <label class="town-btn town-btn-sm town-btn-indigo">
            <span>{{ store.copy.v4.customUploadSpriteBtn }}</span>
            <input type="file" accept="image/png,image/jpeg,image/webp" hidden :disabled="uploadingHeroSprite" @change="handleHeroSpriteUpload" />
          </label>
          <button
            data-df-ui="town"
            class="town-btn town-btn-sm town-btn-brass"
            :disabled="generatingArt"
            @click="handleAiGenHeroSprite21"
          >
            <TownIcon name="sparkles" :size="11" />
            <span>{{ generatingArt ? '...' : store.copy.v4.aiGenSprite21Btn }}</span>
          </button>
          <button data-df-ui="town" class="town-btn town-btn-sm" @click="copySprite21Prompt()">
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
      </details>

      <div class="hero-name-row">
        <input v-model="playerName" type="text" class="hero-name-input" :placeholder="store.copy.wizardPlayerNameDefault" />
        <select :value="origin" class="hero-origin-select" @change="selectOrigin(($event.target as HTMLSelectElement).value as PlayerOrigin)">
          <option v-for="o in origins" :key="o" :value="o">{{ store.copy.wizardOrigins[o].title }}</option>
        </select>
      </div>

      <div class="hero-pips-grid">
        <div v-for="sk in skillList" :key="sk" class="pip-row">
          <span class="pip-label">{{ store.copy.v4.skills[sk].label }}</span>
          <div class="pip-track">
            <button
              v-for="n in 5"
              :key="n"
              data-df-ui="town"
              class="pip-gem"
              :class="{ filled: n <= avatarStats[sk] }"
              @click="setStat(sk, n)"
            />
          </div>
          <span class="pip-num">+{{ avatarStats[sk] }}</span>
        </div>
      </div>
    </div>

    <div class="stage-launch-block">
      <div class="stage-cta-row">
        <button data-df-ui="town" class="town-btn" @click="randomizeSpark">
          <TownIcon name="dice" :size="15" />
          <span>{{ store.copy.v4.wizardRandomBtn }}</span>
        </button>
        <button
          data-df-ui="town"
          class="town-btn town-btn-brass stage-go-btn"
          :disabled="submitting"
          @click="submitCreate"
        >
          <TownIcon name="play" :size="15" />
          <span>{{ store.copy.lobbyCreateConfirm }}</span>
        </button>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.folio-stage {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-height: 0;
  overflow: hidden;
  gap: 10px;
  padding: 14px;
  background: var(--tw-stage-bg);
  border-right: 1px solid var(--tw-brass-dim);
}

.stage-postcard {
  flex-shrink: 0;
  position: relative;
  border-radius: 14px;
  overflow: hidden;
  height: 152px;
  border: 1.5px solid var(--tw-brass-dim);
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.22);
}
.stage-postcard-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.stage-postcard-veil {
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, rgba(10, 14, 22, 0.45) 0%, rgba(10, 14, 22, 0.12) 45%, rgba(10, 14, 22, 0.86) 100%);
}
.stage-postcard-top {
  position: absolute;
  top: 8px;
  left: 8px;
  right: 8px;
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.stage-seal {
  padding: 3px 9px;
  border-radius: 99px;
  background: rgba(182, 132, 54, 0.94);
  color: #fffaf0;
  font-size: 11px;
  font-weight: 800;
}
.stage-seed-tag {
  padding: 3px 8px;
  border-radius: 7px;
  background: rgba(14, 19, 30, 0.8);
  color: #f7e6bf;
  font-size: 10.5px;
  font-weight: 700;
  font-family: monospace;
}
.stage-postcard-bottom {
  position: absolute;
  left: 12px;
  right: 12px;
  bottom: 9px;
}
.stage-postcard-bottom h2 {
  margin: 0;
  font-size: 19px;
  color: #fffaf0 !important;
  text-shadow: 0 2px 6px rgba(0, 0, 0, 0.72);
}
.stage-postcard-bottom p {
  margin: 2px 0 0;
  font-size: 11.5px;
  color: #f3e4c4 !important;
}

.stage-hero-box {
  flex: 1;
  min-height: 0;
  padding: 11px;
  border-radius: 14px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
  gap: 10px;
  overflow-y: auto;
}
.hero-btn-stack {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
}
.hero-token-preview {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 114px;
  gap: 2px;
}
.token-medallion {
  width: 78px;
  height: 78px;
  border-radius: 50%;
  overflow: hidden;
  border: 3px solid var(--tw-brass);
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.35);
}
.token-medallion img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.token-pedestal {
  width: 58px;
  height: 12px;
  border-radius: 50%;
  background: linear-gradient(180deg, #b68436 0%, #5a3816 100%);
  border: 1px solid #f7da94;
}
.token-mode-check {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-weight: 700;
  color: var(--tw-parchment);
  cursor: pointer;
}
.advanced-sprite-box {
  border-radius: 9px;
  padding: 6px 8px;
  background: var(--tw-surface-2);
  border: 1px dashed var(--tw-brass-dim);
  font-size: 11px;
  color: var(--tw-parchment-muted);
}
.advanced-sprite-box summary {
  cursor: pointer;
  font-weight: 700;
  color: var(--tw-brass-bright);
}
.art-extra-input {
  width: 100%;
  margin-top: 6px;
  padding: 6px 9px !important;
  font-size: 11.5px !important;
}
.advanced-sprite-actions {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 7px;
  margin-top: 8px;
}
.advanced-sprite-actions .town-btn {
  width: 100%;
  font-size: 11px;
  padding: 0 8px !important;
}
.wizard-forge-canvas {
  width: 100%;
  height: auto;
  border-radius: 10px;
  border: 1px solid var(--tw-brass-dim);
  cursor: crosshair;
  display: block;
}
.optional-tab {
  border-style: dashed !important;
}
.hero-top-flex {
  display: grid;
  grid-template-columns: 112px 1fr;
  gap: 8px;
  align-items: center;
}
.hero-portrait-col,
.hero-walk-col {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
}
.hero-portrait-img {
  width: 88px;
  height: 88px;
  border-radius: 12px;
  object-fit: cover;
  border: 2px solid var(--tw-brass-dim);
}
.hero-btn-stack {
  display: flex;
  flex-direction: column;
  gap: 5px;
  width: 100%;
}
.hero-btn-stack .town-btn {
  width: 100%;
}
.hero-upload-mini {
  width: 100%;
}
.hero-stage-row {
  display: flex;
  align-items: center;
  gap: 4px;
}
.hero-canvas {
  width: 116px;
  height: 114px;
}
.hero-arrow {
  width: 24px;
  height: 24px;
  padding: 0;
  border-radius: 99px;
}
.hero-name-row {
  display: grid;
  grid-template-columns: 1fr 94px;
  gap: 6px;
}
.hero-name-input,
.hero-origin-select {
  padding: 6px 8px !important;
  font-size: 12px !important;
}

.hero-pips-grid {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.pip-row {
  display: grid;
  grid-template-columns: 42px 1fr 22px;
  align-items: center;
  gap: 7px;
  font-size: 11.5px;
}
.pip-label {
  color: var(--tw-parchment-muted);
  font-weight: 700;
}
.pip-track {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 4px;
}
.pip-gem {
  height: 10px;
  border-radius: 4px;
  border: 1px solid var(--tw-brass-dim);
  background: transparent;
  cursor: pointer;
  padding: 0;
}
.pip-gem.filled {
  background: var(--tw-brass);
  border-color: var(--tw-brass-bright);
}
.pip-num {
  text-align: right;
  font-weight: 800;
  color: var(--tw-brass-bright);
}

.stage-cta-row {
  display: flex;
  gap: 8px;
}
.stage-go-btn {
  flex: 1;
  padding: 10px 14px;
  font-size: 13.5px;
}
.hero-browse-skins-btn {
  margin-top: 4px;
  align-self: center;
  padding: 4px 10px;
  font-size: 11.5px;
}
</style>
