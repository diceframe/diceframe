<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import NewTownWizardModal from './components/NewTownWizardModal.vue'
import TownAiSetupModal from './components/TownAiSetupModal.vue'
import TownIcon from './components/TownIcon.vue'
import { renderHd2dPreviewDataUrl } from './hd2d/hd2dPreview'
import { useToastStore } from '@/stores/useToastStore'
import { townSound } from './sound'
import { useTownStore } from './store'
import type { TownSaveSummary, TownThemeSummary } from './types'
import './town-ui.css'

const store = useTownStore()
const toast = useToastStore()
const confirm = (opts: { title?: string; content: string; danger?: boolean }) =>
  toast.confirm({ title: opts.title || store.copy.lobbyDelete, content: opts.content, danger: opts.danger ?? true })
const router = useRouter()

type LobbyModal = 'none' | 'create' | 'join'
const activeModal = ref<LobbyModal>('none')
const wizardInitialThemeId = ref<string | undefined>(undefined)
const selectedThemeId = ref<string>('')
const joinCode = ref('')
const joinError = ref('')
const launchingThemeId = ref('')

// Cache procedural HD-2D previews so switching spotlight tabs is instant
const previewCache = new Map<string, string>()

function cachedPreviewUrl(
  themeId: string,
  topology: string | undefined,
  seed: string,
  width: number,
  height: number,
): string {
  const key = `${themeId}|${topology || ''}|${seed}|${width}x${height}`
  const hit = previewCache.get(key)
  if (hit) return hit
  const url = renderHd2dPreviewDataUrl(themeId, topology, seed, width, height)
  previewCache.set(key, url)
  return url
}

const featuredThemes = computed(() =>
  store.themes.filter((t) => t.featured || t.engineMode === 'hd21' || t.engineMode === 'worldx21'),
)

watch(
  featuredThemes,
  (list) => {
    if (list.length > 0 && !list.some((t) => t.id === selectedThemeId.value)) {
      selectedThemeId.value = list[0].id
    }
  },
  { immediate: true },
)

const activeTheme = computed<TownThemeSummary | null>(() => {
  const list = featuredThemes.value
  if (!list.length) return null
  return list.find((t) => t.id === selectedThemeId.value) ?? list[0]
})

const sortedSaves = computed<TownSaveSummary[]>(() =>
  [...store.saveSummaries].sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0)),
)

const latestSave = computed<TownSaveSummary | null>(() => sortedSaves.value[0] ?? null)

const aiReady = computed(() => Boolean(store.aiStatus?.llm?.ready))

function themeById(id: string): TownThemeSummary | undefined {
  return store.themes.find((t) => t.id === id)
}

function themeDisplayName(theme: TownThemeSummary): string {
  return store.locale === 'en' ? theme.name_en || theme.name : theme.name
}

function themeLabelForId(id: string): string {
  const found = themeById(id)
  if (!found) return id
  return themeDisplayName(found)
}

function existingSaveForTheme(themeId: string): TownSaveSummary | undefined {
  return sortedSaves.value.find((s) => s.themeId === themeId)
}

function themeStagePreview(theme: TownThemeSummary): string {
  return cachedPreviewUrl(theme.id, theme.defaultTopology, theme.default_seed || 'LOBBY-1', 640, 360)
}

function themeCardThumb(theme: TownThemeSummary): string {
  return cachedPreviewUrl(theme.id, theme.defaultTopology, theme.default_seed || 'LOBBY-1', 200, 120)
}

function saveCardThumb(save: TownSaveSummary): string {
  const th = themeById(save.themeId)
  return cachedPreviewUrl(save.themeId || 'qingyun', th?.defaultTopology, save.seed || 'SAVE-1', 180, 112)
}

const activeBackdropUrl = computed(() => (activeTheme.value ? themeStagePreview(activeTheme.value) : ''))

onMounted(async () => {
  await store.refreshLobbyData()
})

function selectTheme(id: string) {
  if (selectedThemeId.value !== id) {
    townSound.click()
    selectedThemeId.value = id
  }
}

function openCreateWizard(themeId?: string) {
  townSound.click()
  wizardInitialThemeId.value = themeId
  activeModal.value = 'create'
}

function enterTown(id: string) {
  townSound.sealContract()
  router.push({ name: 'town-play', params: { worldId: id } })
}

async function enterOrLaunchFeatured(themeId: string) {
  if (launchingThemeId.value) return
  const existing = existingSaveForTheme(themeId)
  if (existing) {
    enterTown(existing.id)
    return
  }
  const theme = themeById(themeId)
  launchingThemeId.value = themeId
  try {
    const created = await store.createTown(
      theme ? themeDisplayName(theme) : themeId,
      theme?.default_seed || 'WORLD-1',
      theme?.default_biome || 'valley',
      themeId,
    )
    if (created?.id) enterTown(created.id)
  } finally {
    launchingThemeId.value = ''
  }
}

function onWizardCreated(townId: string) {
  activeModal.value = 'none'
  enterTown(townId)
}

async function handleDelete(id: string) {
  if (!(await confirm({ content: store.copy.lobbyDeleteConfirm }))) return
  townSound.click()
  await store.deleteTown(id)
}

function submitJoinFriend() {
  const raw = joinCode.value.trim()
  joinError.value = ''
  if (!raw) {
    joinError.value = store.copy.lobbyShareCodePlaceholder
    return
  }
  const urlMatch = raw.match(/\/town\/play\/([^/?#]+).*?[?&]share=([^&#]+)/)
  if (urlMatch) {
    activeModal.value = 'none'
    router.push({
      name: 'town-play',
      params: { worldId: decodeURIComponent(urlMatch[1]) },
      query: { share: decodeURIComponent(urlMatch[2]) },
    })
    return
  }
  const [tid, sc] = raw.split(':')
  if (tid && sc) {
    activeModal.value = 'none'
    router.push({
      name: 'town-play',
      params: { worldId: tid.trim() },
      query: { share: sc.trim() },
    })
    return
  }
  joinError.value = store.copy.lobbyShareCodePlaceholder
}
</script>

<template>
  <div class="town-screen lb-shell" :data-town-theme="store.uiTheme">
    <!-- Atmospheric blurred world backdrop -->
    <div
      v-if="activeBackdropUrl"
      class="lb-ambient-bg"
      :style="{ backgroundImage: `url(${activeBackdropUrl})` }"
    />
    <div class="lb-vignette" />

    <!-- Clean, restrained top navigation bar -->
    <header class="lb-top">
      <div class="lb-top-left">
        <button
          data-df-ui="town"
          class="lb-ghost-btn"
          @click="router.push({ name: 'overview' })"
        >
          <TownIcon name="back" :size="14" />
          <span>{{ store.copy.backToDiceframe }}</span>
        </button>
        <span class="lb-top-divider" />
        <div class="lb-brand">
          <span class="lb-brand-emblem" />
          <strong>{{ store.copy.v2.lobbyBrandV3Title }}</strong>
          <span class="lb-brand-sub">{{ store.copy.v2.lobbyBrandV3Sub }}</span>
        </div>
      </div>

      <div class="lb-top-actions">
        <button
          data-df-ui="town"
          class="lb-ghost-btn"
          @click="store.aiSetupOpen = true"
        >
          <span class="lb-status-dot" :class="{ online: aiReady }" />
          <span>{{ aiReady ? store.copy.v2.lobbyAiOnline : store.copy.v2.lobbyAiOffline }}</span>
        </button>
        <button
          data-df-ui="town"
          class="lb-ghost-btn"
          @click="activeModal = 'join'"
        >
          <TownIcon name="users" :size="14" />
          <span>{{ store.copy.lobbyJoinFriend }}</span>
        </button>
        <button
          data-df-ui="town"
          class="lb-ghost-btn"
          @click="store.setUiTheme(store.uiTheme === 'obsidian' ? 'parchment' : 'obsidian')"
        >
          <TownIcon :name="store.uiTheme === 'obsidian' ? 'sun' : 'moon'" :size="14" />
          <span>{{ store.uiTheme === 'obsidian' ? store.copy.v4.themeParchment : store.copy.v4.themeObsidian }}</span>
        </button>
      </div>
    </header>

    <!-- Main Scroll Area -->
    <main class="lb-main town-scroll">
      <div class="lb-container">
        <!-- ZONE 1: Above-the-Fold Hero Stage -->
        <section class="lb-hero-stage">
          <!-- Left: Title, Quick CTAs & 4 World Switchers -->
          <div class="lb-hero-left">
            <div class="lb-hero-copy">
              <span class="lb-eyebrow">
                <TownIcon name="sparkles" :size="12" />
                <span>{{ store.copy.v2.lobbyWorldsSectionLabel }}</span>
              </span>
              <h1>{{ store.copy.v2.lobbyFeaturedTitle }}</h1>
              <p>{{ store.copy.v2.lobbyFeaturedSub }}</p>
            </div>

            <!-- Primary CTA Bar (Always above the fold!) -->
            <div class="lb-primary-ctas">
              <button
                v-if="latestSave"
                data-df-ui="town"
                class="town-btn town-btn-brass lb-cta-lg"
                @click="enterTown(latestSave.id)"
              >
                <TownIcon name="play" :size="14" />
                <span>{{ store.copy.v2.lobbyContinueLatestLabel }} · {{ latestSave.name }}</span>
              </button>
              <button
                v-else-if="activeTheme"
                data-df-ui="town"
                class="town-btn town-btn-brass lb-cta-lg"
                :disabled="launchingThemeId === activeTheme.id"
                @click="enterOrLaunchFeatured(activeTheme.id)"
              >
                <TownIcon name="play" :size="14" />
                <span>{{ store.copy.v2.lobbyPlayWorldBtn }} · {{ themeDisplayName(activeTheme) }}</span>
              </button>

              <button
                data-df-ui="town"
                class="town-btn town-btn-indigo lb-cta-lg"
                @click="openCreateWizard(activeTheme?.id)"
              >
                <TownIcon name="plus" :size="14" />
                <span>{{ store.copy.lobbyNewTown }}</span>
              </button>
            </div>

            <!-- Interactive 4-World Selector Grid -->
            <div class="lb-world-picker">
              <button
                v-for="theme in featuredThemes"
                :key="theme.id"
                data-df-ui="town"
                class="lb-world-tab"
                :class="{ active: activeTheme?.id === theme.id }"
                @click="selectTheme(theme.id)"
                @dblclick="enterOrLaunchFeatured(theme.id)"
              >
                <img
                  :src="themeCardThumb(theme)"
                  :alt="themeDisplayName(theme)"
                  class="lb-tab-thumb"
                />
                <div class="lb-tab-meta">
                  <div class="lb-tab-name-row">
                    <strong>{{ themeDisplayName(theme) }}</strong>
                    <span
                      v-if="existingSaveForTheme(theme.id)"
                      class="lb-tab-saved-dot"
                      :title="store.copy.v2.lobbyResumeWorldBtn"
                    />
                  </div>
                  <small>{{ theme.scenarioTitle || theme.subtitle }}</small>
                </div>
              </button>
            </div>
          </div>

          <!-- Right: Featured Live World Spotlight Card -->
          <article v-if="activeTheme" class="lb-stage-card">
            <div class="lb-stage-visual" @click="enterOrLaunchFeatured(activeTheme.id)">
              <img
                :src="themeStagePreview(activeTheme)"
                :alt="themeDisplayName(activeTheme)"
                class="lb-stage-img"
              />
              <div class="lb-stage-grad" />
              <div class="lb-stage-badges">
                <span class="lb-stage-pill">{{ activeTheme.scenarioTitle || activeTheme.subtitle }}</span>
                <span class="lb-stage-pill lb-stage-pill-gold">
                  <TownIcon name="users" :size="12" />
                  <span>{{ store.copy.v2.castCountBadge(activeTheme.characterCount || 6) }}</span>
                </span>
              </div>
              <div class="lb-stage-title-overlay">
                <h2>{{ themeDisplayName(activeTheme) }}</h2>
                <span v-if="store.locale !== 'en' && activeTheme.name_en" class="lb-stage-en">
                  {{ activeTheme.name_en }}
                </span>
              </div>
            </div>

            <div class="lb-stage-body">
              <p class="lb-stage-hook">{{ activeTheme.scenarioHook || activeTheme.subtitle }}</p>

              <div class="lb-stage-footer">
                <!-- Overlapping Pixel-Art Cast Avatars -->
                <div v-if="activeTheme.defaultCast?.length" class="lb-cast-avatars">
                  <img
                    v-for="member in activeTheme.defaultCast.slice(0, 7)"
                    :key="member.id"
                    :src="member.avatarUrl"
                    :alt="member.name"
                    :title="`${member.name} · ${member.roleTitle}`"
                    class="lb-cast-ava"
                  />
                </div>

                <div class="lb-stage-actions">
                  <button
                    data-df-ui="town"
                    class="town-btn"
                    @click="openCreateWizard(activeTheme.id)"
                  >
                    <TownIcon name="sliders" :size="13" />
                    <span>{{ store.copy.v2.lobbyCustomizeWorldBtn }}</span>
                  </button>
                  <button
                    data-df-ui="town"
                    class="town-btn town-btn-green"
                    :disabled="launchingThemeId === activeTheme.id"
                    @click="enterOrLaunchFeatured(activeTheme.id)"
                  >
                    <TownIcon name="play" :size="13" />
                    <span>
                      {{
                        existingSaveForTheme(activeTheme.id)
                          ? store.copy.v2.lobbyResumeWorldBtn
                          : store.copy.v2.lobbyPlayWorldBtn
                      }}
                    </span>
                  </button>
                </div>
              </div>
            </div>
          </article>
        </section>

        <!-- ZONE 2: Saved Timelines -->
        <section class="lb-saves-section">
          <div class="lb-saves-head">
            <div class="lb-saves-title">
              <TownIcon name="scroll" :size="16" />
              <h3>{{ store.copy.v2.lobbySavedTimelinesTitle }}</h3>
              <span class="lb-count-pill">{{ sortedSaves.length }}</span>
            </div>
            <button
              data-df-ui="town"
              class="town-btn town-btn-sm"
              @click="openCreateWizard(activeTheme?.id)"
            >
              <TownIcon name="plus" :size="12" />
              <span>{{ store.copy.lobbyNewTown }}</span>
            </button>
          </div>

          <div v-if="sortedSaves.length === 0" class="lb-empty-card">
            <p>{{ store.copy.lobbyEmptyHint }}</p>
            <button
              data-df-ui="town"
              class="town-btn town-btn-brass"
              @click="openCreateWizard(activeTheme?.id)"
            >
              <TownIcon name="sparkles" :size="14" />
              <span>{{ store.copy.v2.lobbyEmptyCtaBtn }}</span>
            </button>
          </div>

          <div v-else class="lb-save-grid">
            <div v-for="save in sortedSaves" :key="save.id" class="lb-save-card">
              <img
                :src="saveCardThumb(save)"
                :alt="save.name"
                class="lb-save-thumb"
                @click="enterTown(save.id)"
              />
              <div class="lb-save-meta" @click="enterTown(save.id)">
                <div class="lb-save-name">
                  <strong>{{ save.name }}</strong>
                  <span class="lb-theme-tag">{{ themeLabelForId(save.themeId) }}</span>
                </div>
                <small>{{ store.copy.v2.lobbySaveMeta(save.day, save.npcCount || 6, save.seed) }}</small>
              </div>
              <div class="lb-save-btns">
                <button
                  data-df-ui="town"
                  class="town-btn town-btn-sm town-btn-green"
                  @click="enterTown(save.id)"
                >
                  <span>{{ store.copy.lobbyEnter }}</span>
                </button>
                <button
                  data-df-ui="town"
                  class="lb-icon-del"
                  :title="store.copy.lobbyDelete"
                  :aria-label="store.copy.lobbyDelete"
                  @click="handleDelete(save.id)"
                >
                  <TownIcon name="trash" :size="14" />
                </button>
              </div>
            </div>
          </div>
        </section>
      </div>
    </main>

    <NewTownWizardModal
      v-if="activeModal === 'create'"
      :initial-theme-id="wizardInitialThemeId"
      @close="activeModal = 'none'"
      @created="onWizardCreated"
    />

    <TownAiSetupModal />

    <!-- Join Friend Modal -->
    <div v-if="activeModal === 'join'" class="town-overlay-backdrop" @click.self="activeModal = 'none'">
      <div class="tw-card lb-join-modal">
        <h3><TownIcon name="users" :size="17" /> {{ store.copy.lobbyJoinFriend }}</h3>
        <p class="lb-join-hint">{{ store.copy.lobbyJoinHint }}</p>
        <input
          v-model="joinCode"
          class="town-input"
          :placeholder="store.copy.lobbyShareCodePlaceholder"
          @input="joinError = ''"
          @keyup.enter="submitJoinFriend()"
        />
        <p v-if="joinError" class="lb-join-error">{{ joinError }}</p>
        <div class="lb-join-foot">
          <button data-df-ui="town" class="town-btn" @click="activeModal = 'none'">
            {{ store.copy.lobbyCancel }}
          </button>
          <button data-df-ui="town" class="town-btn town-btn-green" @click="submitJoinFriend()">
            {{ store.copy.lobbyJoinAction }}
          </button>
        </div>
      </div>
    </div>
    <div v-if="store.toastMessage" class="lb-toast" role="status" aria-live="polite">
      {{ store.toastMessage }}
    </div>
  </div>
</template>

<style scoped>
.lb-shell {
  background: var(--tw-surface-bottom);
  color: var(--tw-parchment);
}

.lb-toast {
  position: fixed;
  top: 22px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 1200;
  max-width: min(520px, 90vw);
  padding: 10px 18px;
  border-radius: 999px;
  background: rgba(16, 22, 36, 0.96);
  border: 1px solid var(--tw-brass);
  color: var(--tw-parchment);
  font-size: 13px;
  font-weight: 700;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.45);
  text-align: center;
  pointer-events: none;
}

.lb-ambient-bg {
  position: fixed;
  inset: -40px;
  z-index: 201;
  background-size: cover;
  background-position: center;
  filter: blur(34px) saturate(1.15);
  opacity: 0.24;
  pointer-events: none;
  transition: background-image 0.35s ease, opacity 0.35s ease;
}

.lb-vignette {
  position: fixed;
  inset: 0;
  z-index: 202;
  background:
    radial-gradient(ellipse 80% 55% at 68% 22%, rgba(212, 166, 86, 0.1), transparent 65%),
    radial-gradient(circle at 50% 35%, rgba(12, 15, 24, 0.56), rgba(9, 12, 20, 0.94) 82%);
  pointer-events: none;
}

/* ── Top Navigation Bar ── */
.lb-top {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: 210;
  height: 56px;
  padding: 0 clamp(16px, 3vw, 32px);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  background: rgba(12, 15, 24, 0.76);
  backdrop-filter: blur(16px);
  border-bottom: 1px solid var(--tw-brass-dim);
}

.lb-top-left {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.lb-top-divider {
  width: 1px;
  height: 18px;
  background: var(--tw-brass-dim);
  flex-shrink: 0;
}

.lb-brand {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}

.lb-brand-emblem {
  width: 9px;
  height: 9px;
  border-radius: 2px;
  transform: rotate(45deg);
  background: linear-gradient(135deg, #f3d285, #b68436);
  box-shadow: 0 0 10px rgba(212, 166, 86, 0.65);
  align-self: center;
  flex-shrink: 0;
}

.lb-brand strong {
  font-size: 15.5px;
  font-weight: 800;
  letter-spacing: 0.04em;
  color: var(--tw-parchment);
  white-space: nowrap;
}

.lb-brand-sub {
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--tw-parchment-muted);
  white-space: nowrap;
}

.lb-top-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.lb-ghost-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  border-radius: 9px;
  border: 1px solid var(--tw-brass-dim);
  background: rgba(255, 255, 255, 0.04);
  color: var(--tw-parchment);
  font-family: inherit;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease, transform 0.12s ease;
}

.lb-ghost-btn:hover {
  background: var(--tw-brass-faint);
  border-color: var(--tw-brass-bright);
  transform: translateY(-1px);
}

.lb-status-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #f59e0b;
  box-shadow: 0 0 8px rgba(245, 158, 11, 0.6);
  flex-shrink: 0;
}

.lb-status-dot.online {
  background: #34d399;
  box-shadow: 0 0 8px rgba(52, 211, 153, 0.7);
}

/* ── Main Layout ── */
.lb-main {
  position: fixed;
  inset: 56px 0 0 0;
  z-index: 205;
  overflow-y: auto;
  padding: clamp(20px, 3vw, 32px) clamp(16px, 3.5vw, 44px) 44px;
}

.lb-container {
  max-width: 1180px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 24px;
}

/* ── Zone 1: Hero Stage ── */
.lb-hero-stage {
  display: grid;
  grid-template-columns: minmax(340px, 0.94fr) minmax(420px, 1.16fr);
  gap: 24px;
  align-items: stretch;
}

.lb-hero-left {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 18px;
}

.lb-hero-copy {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.lb-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  align-self: flex-start;
  padding: 4px 10px;
  border-radius: 99px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-brass-bright);
  font-size: 11.5px;
  font-weight: 800;
  letter-spacing: 0.04em;
}

.lb-hero-copy h1 {
  margin: 2px 0 0;
  font-size: clamp(24px, 2.7vw, 34px);
  font-weight: 800;
  line-height: 1.18;
  letter-spacing: -0.01em;
  color: var(--tw-parchment);
}

.lb-hero-copy p {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--tw-parchment-muted);
}

.lb-primary-ctas {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.lb-cta-lg {
  height: 40px !important;
  min-height: 40px !important;
  padding: 0 18px !important;
  font-size: 13px !important;
  border-radius: 11px !important;
}

/* 4-World Compact Picker Grid */
.lb-world-picker {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.lb-world-tab {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px;
  border-radius: 12px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease, transform 0.14s ease, box-shadow 0.16s ease;
}

.lb-world-tab:hover {
  border-color: var(--tw-brass-bright);
  transform: translateY(-1px);
}

.lb-world-tab.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.28), inset 0 0 0 1px rgba(243, 210, 133, 0.25);
}

.lb-tab-thumb {
  width: 64px;
  height: 44px;
  border-radius: 8px;
  object-fit: cover;
  flex-shrink: 0;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: #0d121d;
}

.lb-tab-meta {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.lb-tab-name-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.lb-tab-name-row strong {
  font-size: 13px;
  font-weight: 800;
  color: var(--tw-parchment);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.lb-tab-saved-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #34d399;
  box-shadow: 0 0 6px rgba(52, 211, 153, 0.75);
  flex-shrink: 0;
}

.lb-tab-meta small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* Right Featured Spotlight Card */
.lb-stage-card {
  display: flex;
  flex-direction: column;
  border-radius: 18px;
  overflow: hidden;
  background: linear-gradient(180deg, var(--tw-surface-top) 0%, var(--tw-surface-bottom) 100%);
  border: 1px solid var(--tw-brass-dim);
  box-shadow: 0 18px 46px rgba(0, 0, 0, 0.42), inset 0 1px 0 rgba(255, 255, 255, 0.08);
}

.lb-stage-visual {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  overflow: hidden;
  cursor: pointer;
  background: #0d121d;
}

.lb-stage-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  transition: transform 0.4s ease;
}

.lb-stage-visual:hover .lb-stage-img {
  transform: scale(1.03);
}

.lb-stage-grad {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    180deg,
    rgba(8, 11, 18, 0.25) 0%,
    rgba(8, 11, 18, 0.05) 45%,
    rgba(12, 16, 26, 0.92) 100%
  );
  pointer-events: none;
}

.lb-stage-badges {
  position: absolute;
  top: 12px;
  left: 14px;
  right: 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  pointer-events: none;
}

.lb-stage-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 99px;
  background: rgba(12, 16, 26, 0.78);
  backdrop-filter: blur(8px);
  border: 1px solid rgba(255, 255, 255, 0.16);
  color: #f4ebd8;
  font-size: 11.5px;
  font-weight: 700;
}

.lb-stage-pill-gold {
  color: #f5d88f;
  border-color: rgba(212, 166, 86, 0.48);
}

.lb-stage-title-overlay {
  position: absolute;
  left: 16px;
  right: 16px;
  bottom: 12px;
  display: flex;
  align-items: baseline;
  gap: 10px;
  pointer-events: none;
}

.lb-stage-title-overlay h2 {
  margin: 0;
  font-size: 22px;
  font-weight: 800;
  color: #fffaf0;
  text-shadow: 0 2px 12px rgba(0, 0, 0, 0.75);
}

.lb-stage-en {
  font-size: 12.5px;
  font-weight: 600;
  color: rgba(244, 235, 216, 0.78);
  text-shadow: 0 1px 6px rgba(0, 0, 0, 0.75);
}

.lb-stage-body {
  padding: 14px 16px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  flex: 1;
}

.lb-stage-hook {
  margin: 0;
  font-size: 13px;
  line-height: 1.58;
  color: var(--tw-parchment-muted);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.lb-stage-footer {
  margin-top: auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.lb-cast-avatars {
  display: flex;
  align-items: center;
}

.lb-cast-ava {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  object-fit: cover;
  border: 2px solid var(--tw-surface-bottom);
  box-shadow: 0 0 0 1px var(--tw-brass-dim);
  background: var(--tw-input-bg);
  margin-left: -7px;
  transition: transform 0.15s ease, z-index 0.15s ease;
}

.lb-cast-ava:first-child {
  margin-left: 0;
}

.lb-cast-ava:hover {
  transform: translateY(-3px) scale(1.14);
  z-index: 3;
}

.lb-stage-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}

/* ── Zone 2: Saved Timelines ── */
.lb-saves-section {
  padding: 16px 18px 18px;
  border-radius: 16px;
  background: linear-gradient(180deg, var(--tw-surface-top) 0%, var(--tw-surface-bottom) 100%);
  border: 1px solid var(--tw-brass-dim);
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.24);
}

.lb-saves-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 14px;
}

.lb-saves-title {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--tw-brass-bright);
}

.lb-saves-title h3 {
  margin: 0;
  font-size: 14.5px;
  font-weight: 800;
  color: var(--tw-parchment);
}

.lb-count-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 22px;
  height: 20px;
  padding: 0 6px;
  border-radius: 99px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-brass-bright);
  font-size: 11px;
  font-weight: 800;
}

.lb-empty-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 26px 16px;
  border-radius: 12px;
  border: 1px dashed var(--tw-brass-dim);
  background: var(--tw-input-bg);
  text-align: center;
}

.lb-empty-card p {
  margin: 0;
  font-size: 13px;
  color: var(--tw-parchment-muted);
}

.lb-save-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(330px, 1fr));
  gap: 12px;
}

.lb-save-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 12px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  transition: border-color 0.16s ease, transform 0.14s ease, box-shadow 0.16s ease;
}

.lb-save-card:hover {
  border-color: var(--tw-brass-bright);
  transform: translateY(-1px);
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.22);
}

.lb-save-thumb {
  width: 78px;
  height: 50px;
  border-radius: 8px;
  object-fit: cover;
  flex-shrink: 0;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: #0d121d;
  cursor: pointer;
}

.lb-save-meta {
  min-width: 0;
  flex: 1;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.lb-save-name {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}

.lb-save-name strong {
  font-size: 13.5px;
  font-weight: 800;
  color: var(--tw-parchment);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.lb-theme-tag {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 7px;
  border-radius: 99px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-brass-bright);
  white-space: nowrap;
  flex-shrink: 0;
}

.lb-save-meta small {
  font-size: 11.5px;
  color: var(--tw-parchment-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.lb-save-btns {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.lb-icon-del {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  padding: 0;
  border-radius: 9px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--tw-parchment-muted);
  cursor: pointer;
  transition: color 0.15s ease, background 0.15s ease, border-color 0.15s ease;
}

.lb-icon-del:hover {
  color: #fca5a5;
  background: rgba(168, 50, 50, 0.22);
  border-color: rgba(252, 165, 165, 0.38);
}

/* ── Join Friend Modal ── */
.lb-join-modal {
  width: min(440px, 92vw);
  padding: 20px 22px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.lb-join-modal h3 {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 7px;
}

.lb-join-hint {
  margin: 0;
  font-size: 13px;
  color: var(--tw-parchment-muted);
}

.lb-join-error {
  margin: 0;
  font-size: 12px;
  font-weight: 700;
  color: var(--tw-crimson);
}

.lb-join-foot {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

/* ── Responsive ── */
@media (max-width: 960px) {
  .lb-hero-stage {
    grid-template-columns: 1fr;
  }
  .lb-brand-sub {
    display: none;
  }
}

@media (max-width: 600px) {
  .lb-world-picker {
    grid-template-columns: 1fr;
  }
  .lb-save-grid {
    grid-template-columns: 1fr;
  }
  .lb-ghost-btn span {
    display: none;
  }
}
</style>
