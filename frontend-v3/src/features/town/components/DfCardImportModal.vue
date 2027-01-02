<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { CharacterPortrait } from '@/api/types'
import PortraitImage from '@/components/PortraitImage.vue'
import { useTownStore } from '../store'
import TownIcon from './TownIcon.vue'

const store = useTownStore()

const selectedCardId = ref('')
const selectedSkinUrl = ref('')
const customUploadedSheet = ref('')
const customUploadedPortrait = ref('')
const uploading = ref(false)
const importing = ref(false)

watch(
  () => store.dfImportOpen,
  async (open) => {
    if (!open) return
    await Promise.all([store.refreshDfBridges(), store.refreshWardrobe()])
    if (!selectedCardId.value && store.dfCharacters.length > 0) {
      selectedCardId.value = store.dfCharacters[0].id
    }
    if (!selectedSkinUrl.value && store.wardrobe.length > 0) {
      selectedSkinUrl.value = store.wardrobe[0].spriteSheetUrl
    }
  },
)

const selectedCard = computed(() => store.dfCharacters.find((c) => c.id === selectedCardId.value) ?? null)

const effectiveSheetUrl = computed(() => customUploadedSheet.value || selectedSkinUrl.value)

async function copy21FramePrompt() {
  const card = selectedCard.value
  const name = card?.name || 'My Character'
  const desc = card?.summary || 'Custom RPG character'
  const prompt = store.copy.v2.spritePromptBuilder(name, desc)
  try {
    await navigator.clipboard.writeText(prompt)
    store.notify(store.copy.v2.customSpriteCopiedToast)
  } catch {
    store.notify(prompt.slice(0, 80))
  }
}

async function onFileSelected(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  uploading.value = true
  try {
    const res = await store.uploadCustomSpriteFile(file)
    if (res.ok) {
      customUploadedSheet.value = res.spriteSheetUrl
      customUploadedPortrait.value = res.portraitUrl
      store.notify(store.copy.v2.customSpriteReady)
    }
  } finally {
    uploading.value = false
    input.value = ''
  }
}

async function submitImport() {
  if (!selectedCardId.value || importing.value) return
  importing.value = true
  try {
    const ok = await store.inviteDfCharacter(selectedCardId.value, {
      spriteSheetUrl: effectiveSheetUrl.value,
      customPortraitUrl: selectedCard.value?.avatarUrl ? '' : customUploadedPortrait.value,
    })
    if (ok) {
      customUploadedSheet.value = ''
      customUploadedPortrait.value = ''
      store.dfImportOpen = false
    }
  } finally {
    importing.value = false
  }
}
</script>

<template>
  <div
    v-if="store.dfImportOpen && store.activeTown"
    class="town-overlay-backdrop"
    @click.self="store.dfImportOpen = false"
  >
    <div class="tw-card tw-df-modal">
      <div class="tw-df-head">
        <div>
          <h3>{{ store.copy.v2.dfImportModalTitle }}</h3>
          <p class="tw-df-sub">{{ store.copy.v2.dfImportModalSub }}</p>
        </div>
        <button data-df-ui="town" class="town-btn" @click="store.dfImportOpen = false">
          <TownIcon name="close" :size="15" />
        </button>
      </div>

      <div class="tw-df-body town-scroll">
        <!-- Section 1: DF Character Cards -->
        <div class="tw-df-section">
          <h4>{{ store.copy.dfImportCharacterTitle }}</h4>
          <p v-if="store.dfCharacters.length === 0" class="tw-df-empty">
            {{ store.copy.dfImportCharacterEmpty }}
          </p>
          <div v-else class="tw-card-grid">
            <button
              v-for="card in store.dfCharacters"
              :key="card.id"
              data-df-ui="town"
              class="tw-df-card-btn"
              :class="{ active: selectedCardId === card.id }"
              @click="selectedCardId = card.id"
            >
              <img v-if="card.avatarUrl" :src="card.avatarUrl" :alt="card.name" class="tw-df-card-ava" />
              <PortraitImage
                v-else-if="card.portrait"
                :portrait="(card.portrait as CharacterPortrait)"
                :name="card.name"
                :size="38"
                class="tw-df-card-ava"
              />
              <span v-else class="tw-df-card-ava fallback">{{ card.name.slice(0, 1) }}</span>
              <div class="tw-df-card-meta">
                <strong>{{ card.name }}</strong>
                <small>{{ card.roleTitle || card.summary || 'DiceFrame' }}</small>
              </div>
            </button>
          </div>
        </div>

        <!-- Section 2: Built-In 13-Skin 21-Frame Wardrobe -->
        <div class="tw-df-section">
          <h4>{{ store.copy.v2.wardrobePickLabel }}</h4>
          <div class="tw-wardrobe-grid">
            <button
              v-for="skin in store.wardrobe"
              :key="skin.id"
              data-df-ui="town"
              class="tw-skin-chip"
              :class="{ active: !customUploadedSheet && selectedSkinUrl === skin.spriteSheetUrl }"
              @click="selectedSkinUrl = skin.spriteSheetUrl; customUploadedSheet = ''"
            >
              <img :src="skin.portraitUrl" :alt="skin.label" class="tw-skin-ava" />
              <div class="tw-skin-info">
                <strong>{{ skin.label }}</strong>
                <small>{{ skin.roleTitle }}</small>
              </div>
            </button>
          </div>
        </div>

        <!-- Section 3: Custom 21-Frame Green-Screen Upload (Auto Chromakey) -->
        <div class="tw-df-section tw-custom-box">
          <h4>{{ store.copy.v2.customSpriteTitle }}</h4>
          <p class="tw-df-sub">{{ store.copy.v2.customSpriteDesc }}</p>
          <div class="tw-custom-actions">
            <a
              href="/shared-assets/town-assets/worlds/templates/reference-21frame.png"
              download="reference-21frame.png"
              class="tw-link-btn"
            >
              <TownIcon name="save" :size="14" />
              <span>{{ store.copy.v2.customSpriteDownloadTpl }}</span>
            </a>
            <button data-df-ui="town" class="town-btn" @click="copy21FramePrompt()">
              <TownIcon name="scroll" :size="14" />
              <span>{{ store.copy.v2.customSpriteCopyPrompt }}</span>
            </button>
            <label class="tw-upload-btn">
              <TownIcon name="sparkles" :size="14" />
              <span>{{ uploading ? '...' : store.copy.v2.customSpriteUploadBtn }}</span>
              <input type="file" accept="image/png,image/webp,image/jpeg" hidden @change="onFileSelected" />
            </label>
          </div>
          <div v-if="customUploadedPortrait" class="tw-custom-preview">
            <img :src="customUploadedPortrait" alt="custom preview" class="tw-skin-ava" />
            <span>{{ store.copy.v2.customSpriteReady }}</span>
          </div>
        </div>

        <!-- Section 4: Bind DF Lorebooks (Read-Only) -->
        <div class="tw-df-section">
          <h4>{{ store.copy.dfLorebooksTitle }}</h4>
          <p v-if="store.dfLorebooks.length === 0" class="tw-df-empty">
            {{ store.copy.dfLorebooksEmpty }}
          </p>
          <div v-else class="tw-lore-chips">
            <button
              v-for="lb in store.dfLorebooks"
              :key="lb.id"
              data-df-ui="town"
              class="tw-lore-btn"
              :class="{ active: (store.activeTown.lorebookWorldIds ?? []).includes(lb.id) }"
              @click="store.toggleLorebookBinding(lb.id)"
            >
              <TownIcon name="book" :size="13" />
              <span>{{ lb.name }} ({{ lb.entryCount }})</span>
            </button>
          </div>
        </div>
      </div>

      <div class="tw-df-foot">
        <button data-df-ui="town" class="town-btn" @click="store.dfImportOpen = false">
          {{ store.copy.lobbyCancel }}
        </button>
        <button
          data-df-ui="town"
          class="town-btn town-btn-indigo"
          :disabled="!selectedCardId || importing"
          @click="submitImport()"
        >
          <TownIcon name="users" :size="15" />
          <span>{{ store.copy.dfImportCharacterBtn }}</span>
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.tw-df-modal {
  width: min(820px, 94vw);
  max-height: 88vh;
  padding: 20px 22px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.tw-df-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.tw-df-head h3 {
  margin: 0;
  font-size: 18px;
}

.tw-df-sub {
  margin: 4px 0 0;
  font-size: 12.5px;
  color: #b5ab98;
  line-height: 1.5;
}

.tw-df-body {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-right: 4px;
}

.tw-df-section h4 {
  margin: 0 0 8px;
  font-size: 13.5px;
  font-weight: 700;
  color: #f2cf83 !important;
}

.tw-df-empty {
  margin: 0;
  font-size: 12.5px;
  color: #a99f8b;
}

.tw-card-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 8px;
}

.tw-df-card-btn {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: 12px;
  border: 1px solid rgba(212, 166, 86, 0.24);
  background: rgba(11, 16, 25, 0.78);
  text-align: left;
  cursor: pointer;
}
.tw-df-card-btn.active {
  border-color: #f2cf83;
  background: rgba(42, 34, 21, 0.85);
}

.tw-df-card-ava {
  width: 40px;
  height: 40px;
  border-radius: 10px;
  object-fit: cover;
  flex-shrink: 0;
}
.tw-df-card-ava.fallback {
  display: flex;
  align-items: center;
  justify-content: center;
  background: #544bc4;
  color: #ffffff;
  font-weight: 800;
}

.tw-df-card-meta {
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.tw-df-card-meta strong {
  font-size: 13px;
  color: #f5efe0;
}
.tw-df-card-meta small {
  font-size: 11px;
  color: #a99f8b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tw-wardrobe-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 7px;
}

.tw-skin-chip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border-radius: 11px;
  border: 1px solid rgba(212, 166, 86, 0.22);
  background: rgba(12, 17, 26, 0.78);
  text-align: left;
  cursor: pointer;
}
.tw-skin-chip.active {
  border-color: #34d399;
  background: rgba(14, 52, 42, 0.82);
}

.tw-skin-ava {
  width: 36px;
  height: 36px;
  border-radius: 9px;
  object-fit: cover;
  background: #171f2e;
  flex-shrink: 0;
}

.tw-skin-info {
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.tw-skin-info strong {
  font-size: 12.5px;
  color: #f5efe0;
}
.tw-skin-info small {
  font-size: 10.5px;
  color: #a99f8b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tw-custom-box {
  padding: 12px 14px;
  border-radius: 13px;
  background: rgba(10, 14, 22, 0.76);
  border: 1px dashed rgba(212, 166, 86, 0.36);
}

.tw-custom-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}

.tw-link-btn,
.tw-upload-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 13px;
  border-radius: 10px;
  border: 1px solid rgba(212, 166, 86, 0.34);
  background: rgba(25, 33, 48, 0.9);
  color: #f5efe0;
  font-size: 12.5px;
  font-weight: 600;
  text-decoration: none;
  cursor: pointer;
}
.tw-upload-btn {
  background: linear-gradient(180deg, #1b8c68, #13684d);
  border-color: rgba(110, 231, 183, 0.52);
  color: #ecfdf5;
}

.tw-custom-preview {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 10px;
  font-size: 12.5px;
  font-weight: 700;
  color: #34d399;
}

.tw-lore-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.tw-lore-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 11px;
  border-radius: 99px;
  border: 1px solid rgba(15, 23, 42, 0.14);
  background: #ffffff;
  color: #334155;
  font-size: 12px;
  font-weight: 600;
}
.tw-lore-btn.active {
  background: #4f46e5;
  border-color: #4f46e5;
  color: #ffffff;
}

.tw-df-foot {
  display: flex;
  justify-content: flex-end;
  gap: 9px;
  padding-top: 8px;
  border-top: 1px solid rgba(15, 23, 42, 0.08);
}
</style>
