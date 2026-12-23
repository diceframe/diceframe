<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import NewTownWizardModal from './components/NewTownWizardModal.vue'
import TownAiSetupModal from './components/TownAiSetupModal.vue'
import TownLobbyHeroPanel from './components/TownLobbyHeroPanel.vue'
import TownLobbyJoinFriendModal from './components/TownLobbyJoinFriendModal.vue'
import TownLobbySavesSection from './components/TownLobbySavesSection.vue'
import TownLobbyStageCard from './components/TownLobbyStageCard.vue'
import TownLobbyTopBar from './components/TownLobbyTopBar.vue'
import { useToastStore } from '@/stores/useToastStore'
import {
  isFeaturedLobbyTheme,
  lobbyThemeDisplayName,
  parseJoinCodeInput,
  sortTownSavesByUpdated,
} from './composables/lobbyHelpers'
import { themedStagePreviewUrl } from './composables/useLobbyPreview'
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

const featuredThemes = computed(() => store.themes.filter((t) => isFeaturedLobbyTheme(t)))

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

const sortedSaves = computed<TownSaveSummary[]>(() => sortTownSavesByUpdated(store.saveSummaries))

const latestSave = computed<TownSaveSummary | null>(() => sortedSaves.value[0] ?? null)

const aiReady = computed(() => Boolean(store.aiStatus?.llm?.ready))

function themeById(id: string): TownThemeSummary | undefined {
  return store.themes.find((t) => t.id === id)
}

function themeDisplayName(theme: TownThemeSummary): string {
  return lobbyThemeDisplayName(theme, store.locale)
}

function existingSaveForTheme(themeId: string): TownSaveSummary | undefined {
  return sortedSaves.value.find((s) => s.themeId === themeId)
}

const activeBackdropUrl = computed(() => (activeTheme.value ? themedStagePreviewUrl(activeTheme.value) : ''))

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
  const parsed = parseJoinCodeInput(joinCode.value)
  joinError.value = ''
  if (parsed.kind === 'empty') {
    joinError.value = store.copy.lobbyShareCodePlaceholder
    return
  }
  if (parsed.kind === 'url') {
    activeModal.value = 'none'
    router.push({
      name: 'town-play',
      params: { worldId: parsed.worldId },
      query: { share: parsed.share },
    })
    return
  }
  if (parsed.kind === 'pair') {
    activeModal.value = 'none'
    router.push({
      name: 'town-play',
      params: { worldId: parsed.worldId },
      query: { share: parsed.share },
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

    <TownLobbyTopBar
      :ai-ready="aiReady"
      @open-join="activeModal = 'join'"
    />

    <!-- Main Scroll Area -->
    <main class="lb-main town-scroll">
      <div class="lb-container">
        <!-- ZONE 1: Above-the-Fold Hero Stage -->
        <section class="lb-hero-stage">
          <TownLobbyHeroPanel
            :featured-themes="featuredThemes"
            :active-theme="activeTheme"
            :latest-save="latestSave"
            :sorted-saves="sortedSaves"
            :launching-theme-id="launchingThemeId"
            @select-theme="selectTheme"
            @enter-town="enterTown"
            @enter-or-launch="enterOrLaunchFeatured"
            @open-create="openCreateWizard"
          />

          <TownLobbyStageCard
            v-if="activeTheme"
            :active-theme="activeTheme"
            :sorted-saves="sortedSaves"
            :launching-theme-id="launchingThemeId"
            @enter-or-launch="enterOrLaunchFeatured"
            @open-create="openCreateWizard"
          />
        </section>

        <!-- ZONE 2: Saved Timelines -->
        <TownLobbySavesSection
          :sorted-saves="sortedSaves"
          :active-theme="activeTheme"
          @open-create="openCreateWizard"
          @enter-town="enterTown"
          @delete-save="handleDelete"
        />
      </div>
    </main>

    <NewTownWizardModal
      v-if="activeModal === 'create'"
      :initial-theme-id="wizardInitialThemeId"
      @close="activeModal = 'none'"
      @created="onWizardCreated"
    />

    <TownAiSetupModal />

    <TownLobbyJoinFriendModal
      v-if="activeModal === 'join'"
      v-model:join-code="joinCode"
      v-model:join-error="joinError"
      @close="activeModal = 'none'"
      @submit="submitJoinFriend()"
    />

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

/* ── Responsive ── */
@media (max-width: 960px) {
  .lb-hero-stage {
    grid-template-columns: 1fr;
  }
}
</style>
