<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Eye, EyeOff, Moon, Sun } from 'lucide-vue-next'
import BrandLogo from '@/components/BrandLogo.vue'
import AccessPasswordHelp from './AccessPasswordHelp.vue'
import FirstRunSetupForm from './FirstRunSetupForm.vue'
import { LOGIN_DOOR_FALLBACK_IMAGE, loginDoorCopy, type LoginDoorScene } from './loginDoorCopy'
import { configApi } from '@/api/endpoints'
import {
  api,
  backendUrlFromShareLink,
  currentBackendUrl,
  errorMessage,
  isStandaloneFrontend,
  normalizeBackendUrl,
  setAccessToken,
  setBackendUrl,
  validateAccessToken,
} from '@/api/client'
import type { AppConfig } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useLoginDoorCarousel } from '@/composables/useLoginDoorCarousel'
import { useThemeState } from '@/lib/theme'
import { useSettingsStore } from '@/stores/useSettingsStore'

const DOOR_INDEX_KEY = 'diceframe:login:door:v1'

const route = useRoute()
const router = useRouter()
const { locale, t, options: localeOptions } = useAppLocale()
const { mode, previews, customFlags, selectedPresets, backgroundPresets, toggleThemeMode } = useThemeState()
const settingsStore = useSettingsStore()

const doorCopy = computed(() => loginDoorCopy(locale.value))

function readInitialDoorIndex(sceneCount: number): number {
  try {
    const raw = localStorage.getItem(DOOR_INDEX_KEY)
    const prev = raw === null ? -1 : Number(raw)
    const next = Number.isInteger(prev) && prev >= 0 ? (prev + 1) % sceneCount : 0
    localStorage.setItem(DOOR_INDEX_KEY, String(next))
    return next
  } catch {
    return 0
  }
}

const customBackdropUrl = computed(() => {
  if (customFlags.login) return previews.login
  if (selectedPresets.login !== backgroundPresets.login[0]?.id) return previews.login
  if (customFlags.atmosphere) return previews.atmosphere
  return ''
})

const scenes = computed<LoginDoorScene[]>(() => {
  if (!customBackdropUrl.value) return doorCopy.value.scenes
  return [
    {
      id: 'custom',
      index: '00',
      tag: doorCopy.value.customTag,
      title: doorCopy.value.customTitle,
      description: doorCopy.value.customDescription,
      image: customBackdropUrl.value,
      focusPosition: 'center center',
    },
    ...doorCopy.value.scenes,
  ]
})

const userPickedScene = ref(false)
const activeSceneId = ref(doorCopy.value.scenes[readInitialDoorIndex(4)]?.id || 'citadel')

watch(
  customBackdropUrl,
  (url) => {
    if (url && !userPickedScene.value) {
      activeSceneId.value = 'custom'
    } else if (!url && activeSceneId.value === 'custom') {
      activeSceneId.value = doorCopy.value.scenes[0]?.id || 'citadel'
    }
  },
  { immediate: true },
)

const activeDoor = computed(() => scenes.value.find(s => s.id === activeSceneId.value) || scenes.value[0]!)

const failedSceneIds = ref<Record<string, boolean>>({})
function sceneImage(scene: LoginDoorScene): string {
  return failedSceneIds.value[scene.id] ? LOGIN_DOOR_FALLBACK_IMAGE : scene.image
}
function onSceneImageError(scene: LoginDoorScene) {
  if (scene.image === LOGIN_DOOR_FALLBACK_IMAGE || failedSceneIds.value[scene.id]) return
  failedSceneIds.value = { ...failedSceneIds.value, [scene.id]: true }
}

function persistDoorIndex(sceneId: string) {
  const builtinIdx = doorCopy.value.scenes.findIndex(s => s.id === sceneId)
  if (builtinIdx >= 0) {
    try {
      localStorage.setItem(DOOR_INDEX_KEY, String(builtinIdx))
    } catch { /* ignore */ }
  }
}

const {
  pausedByHover: scenesHovered,
  pausedByFocus: scenesFocused,
  stop: stopAutoRotate,
} = useLoginDoorCarousel({
  builtinScenes: () => doorCopy.value.scenes,
  activeSceneId,
  onAdvance: persistDoorIndex,
})

function selectDoor(sceneId: string) {
  stopAutoRotate()
  userPickedScene.value = true
  activeSceneId.value = sceneId
  persistDoorIndex(sceneId)
}

const password = ref('')
const showPassword = ref(false)
const busy = ref(false)
const error = ref('')
const showForgotHint = ref(false)
const firstRunEligible = ref(false)
const firstRunChecked = ref(false)
const useStandardLogin = ref(false)
const inFirstRunMode = computed(() => firstRunEligible.value && !useStandardLogin.value)

const standalone = isStandaloneFrontend()
const serverUrl = ref(currentBackendUrl())
const serverConnected = ref(!standalone || Boolean(serverUrl.value))
const serverNeedsPassword = ref(true)
const serverBusy = ref(false)
const serverError = ref('')
const authFormEligible = computed(() => !standalone || (serverConnected.value && serverNeedsPassword.value))
const authFormsPending = computed(() => {
  if (!authFormEligible.value) return false
  if (standalone && serverBusy.value) return true
  return !firstRunChecked.value
})

function resolveRedirectPath(raw: unknown): string {
  if (typeof raw !== 'string') return '/overview'
  let target = raw.trim()
  if (!target) return '/overview'
  // Support `#/foo` and `/#/foo` hash redirect paths produced by standalone/v2 links
  if (target.startsWith('/#/')) target = target.slice(2)
  else if (target.startsWith('#/')) target = target.slice(1)
  // Reject external / protocol-relative URLs (open-redirect defense)
  if (!target.startsWith('/') || target.startsWith('//') || target.startsWith('/login')) return '/overview'
  return target
}

async function navigateAfterLogin() {
  await settingsStore.load().catch(() => {})
  await router.replace(resolveRedirectPath(route.query.redirect))
}

async function connectServer() {
  const normalized = normalizeBackendUrl(serverUrl.value)
  if (!normalized) {
    serverError.value = t('invalidServerAddress')
    serverConnected.value = false
    return
  }
  serverBusy.value = true
  serverError.value = ''
  firstRunChecked.value = false
  firstRunEligible.value = false
  try {
    setBackendUrl(normalized)
    serverUrl.value = normalized
    const cfg = await api<AppConfig>('/config')
    serverConnected.value = true
    serverNeedsPassword.value = Boolean(cfg.access_password?.configured)
    await checkFirstRunEligible()
    if (!serverNeedsPassword.value) await navigateAfterLogin()
  } catch (err) {
    serverConnected.value = false
    serverError.value = errorMessage(err) || t('serverConnectionFailed')
  } finally {
    serverBusy.value = false
  }
}

async function checkFirstRunEligible() {
  try {
    const res = await configApi.firstRunStatus()
    firstRunEligible.value = Boolean(res?.eligible)
  } catch {
    firstRunEligible.value = false
  } finally {
    firstRunChecked.value = true
  }
}

async function onFirstRunCompleted() {
  firstRunEligible.value = false
  await navigateAfterLogin()
}

async function onSubmit() {
  if (standalone && !serverConnected.value) {
    await connectServer()
    return
  }
  if (!serverNeedsPassword.value) {
    await navigateAfterLogin()
    return
  }
  const value = password.value.trim()
  if (!value) {
    error.value = t('enterAccessPassword')
    return
  }
  busy.value = true
  error.value = ''
  try {
    await validateAccessToken(value)
    setAccessToken(value)
    await navigateAfterLogin()
  } catch (err) {
    error.value = errorMessage(err) || t('validationFailed')
  } finally {
    busy.value = false
  }
}

async function claimPairingFromQuery() {
  const pairCode = typeof route.query.pair === 'string' ? route.query.pair.trim() : ''
  if (!pairCode) return
  busy.value = true
  error.value = ''
  try {
    const res = await api<{ ok?: boolean; device_token?: string; error?: string }>('/pairing/claim', {
      method: 'POST',
      body: JSON.stringify({ code: pairCode, label: navigator.userAgent.slice(0, 60) }),
    })
    if (!res.device_token) throw new Error(res.error || t('validationFailed'))
    setAccessToken(res.device_token)
    const nextQuery = { ...route.query }
    delete nextQuery.pair
    await router.replace({ name: 'login', query: nextQuery })
    await navigateAfterLogin()
  } catch (err) {
    error.value = errorMessage(err) || t('validationFailed')
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  if (standalone) {
    const queryServer = typeof route.query.server === 'string' ? normalizeBackendUrl(route.query.server) : ''
    const linkServer = queryServer || backendUrlFromShareLink()
    if (linkServer) {
      setBackendUrl(linkServer)
      serverUrl.value = linkServer
    }
    if (serverUrl.value) await connectServer()
  }
  await claimPairingFromQuery()
  if (!standalone) await checkFirstRunEligible()
})
</script>

<template>
  <main class="min-h-dvh w-full bg-[var(--bg-canvas)] text-[var(--text-primary)] overflow-hidden">
    <!-- Approved Folio Split-Screen Editorial Layout (Auto-detects browser language directly; 5-locale switcher below login form) -->
    <div class="min-h-dvh w-full grid grid-cols-1 lg:grid-cols-[minmax(0,1.38fr)_minmax(420px,0.82fr)]">
      <!-- Left Atmospheric Door Canvas (Seamless dark blend in dark mode; crisp framed editorial plate in light mode) -->
      <aside
        class="hidden lg:block relative"
        :class="mode === 'dark' ? 'df-on-media overflow-hidden bg-[var(--auth-stage-bg)]' : 'p-4 pr-0 bg-[var(--bg-canvas)]'"
        @mouseenter="scenesHovered = true"
        @mouseleave="scenesHovered = false"
        @focusin="scenesFocused = true"
        @focusout="scenesFocused = false"
      >
        <div
          class="df-on-media relative w-full h-full overflow-hidden bg-[var(--auth-stage-bg)]"
          :class="mode === 'light' ? 'rounded-[22px] ring-1 ring-black/10 shadow-[0_22px_50px_-24px_var(--auth-hero-shadow-color)]' : ''"
        >
          <img
            v-for="scene in scenes"
            :key="scene.id"
            :src="sceneImage(scene)"
            alt=""
            class="absolute inset-0 w-full h-full object-cover block select-none transition-opacity duration-700 ease-out motion-reduce:transition-none"
            :class="scene.id === activeDoor.id ? 'opacity-100' : 'opacity-0'"
            :style="{ objectPosition: scene.focusPosition }"
            :aria-hidden="scene.id === activeDoor.id ? undefined : 'true'"
            @error="onSceneImageError(scene)"
          />
          <div
            class="pointer-events-none absolute inset-0"
            :style="mode === 'dark'
              ? 'background: linear-gradient(180deg, var(--auth-hero-scrim-stop-16) 0%, transparent 26%, transparent 68%, var(--auth-hero-scrim-stop-74) 100%), linear-gradient(90deg, transparent 76%, color-mix(in srgb, var(--bg-canvas) 92%, transparent) 97%, var(--bg-canvas) 100%);'
              : 'background: var(--auth-hero-scrim-light);'"
          />
          <!-- Bottom-Left Minimal Scene Door Switcher -->
          <nav
            class="absolute left-[clamp(24px,2.8vw,44px)] bottom-7 z-10 flex flex-wrap items-center gap-x-6 gap-y-2"
            :aria-label="doorCopy.eyebrow"
          >
            <button
              v-for="scene in scenes"
              :key="scene.id"
              type="button"
              class="inline-flex items-center gap-2 py-1 text-xs font-medium cursor-pointer transition-colors"
              :class="scene.id === activeDoor.id ? 'text-[var(--auth-door-text-active)]' : 'text-[var(--auth-door-text-idle)]/60 hover:text-white/95'"
              :aria-current="scene.id === activeDoor.id ? 'true' : undefined"
              @click="selectDoor(scene.id)"
            >
              <i
                class="block h-[2px] rounded-full transition-all duration-200"
                :class="scene.id === activeDoor.id ? 'w-7 bg-[var(--accent)]' : 'w-[18px] bg-white/30'"
                aria-hidden="true"
              />
              <span class="drop-shadow-[0_1px_8px_var(--auth-door-text-shadow-color)]">{{ scene.tag }}</span>
            </button>
          </nav>
        </div>
      </aside>

      <!-- Right Frameless Editorial Form Pane -->
      <div
        class="relative flex flex-col justify-between min-h-dvh px-6 sm:px-10 lg:px-[clamp(36px,4.8vw,76px)] pt-10 pb-7"
        style="background: radial-gradient(circle at 82% 8%, color-mix(in srgb, var(--accent) 7%, transparent), transparent 46%), var(--bg-canvas);"
      >
        <!-- Top Row: Subtle Theme Toggle -->
        <div class="flex items-center justify-end h-8">
          <button
            type="button"
            class="h-8 w-8 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 grid place-items-center text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] cursor-pointer transition-colors"
            :aria-label="mode === 'dark' ? t('switchToLightTheme') : t('switchToDarkTheme')"
            @click="toggleThemeMode"
          >
            <Sun v-if="mode === 'dark'" class="h-4 w-4" />
            <Moon v-else class="h-4 w-4" />
          </button>
        </div>

        <!-- Frameless Editorial Form Column (Zero Card-Inside-Pane Boxing) -->
        <section class="w-full max-w-[348px] mx-auto">
          <div class="mb-7 text-[var(--accent)]">
            <BrandLogo :size="36" with-text />
          </div>

          <header class="mb-7 text-left">
            <h1 class="text-[24px] font-semibold tracking-tight leading-snug text-[var(--text-primary)]">
              {{ inFirstRunMode ? t('firstRunSetupTitle') : doorCopy.welcomeTitle }}
            </h1>
            <p class="mt-2 text-[13.5px] leading-relaxed text-[var(--text-muted)]">
              {{ inFirstRunMode ? t('firstRunSetupDesc') : t('loginHelp') }}
            </p>
          </header>

          <!-- Standalone Frontend Server Connection -->
          <div v-if="standalone" class="space-y-2.5 mb-5">
            <label class="block space-y-2 text-xs font-medium text-[var(--text-secondary)]">
              <span>{{ t('serverAddress') }}</span>
              <input
                v-model="serverUrl"
                type="url"
                autocomplete="url"
                :placeholder="t('serverAddressPlaceholder')"
                class="h-11 w-full rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/75 px-3.5 text-sm text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)] focus:bg-[var(--bg-surface-1)]"
              />
            </label>
            <button
              type="button"
              :disabled="serverBusy"
              class="h-[42px] w-full rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[13.5px] font-semibold text-[var(--text-primary)] hover:border-[var(--accent-border)] cursor-pointer disabled:opacity-50"
              @click="connectServer"
            >
              {{ serverBusy ? t('connecting') : t('connectServer') }}
            </button>
            <p class="text-xs text-[var(--text-muted)]">{{ t('serverConnectionHint') }}</p>
            <p v-if="serverConnected" class="text-xs text-[var(--success)]">{{ t('serverConnected') }}</p>
            <p v-if="serverError" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]">{{ serverError }}</p>
          </div>

          <!-- Wait for first-run status before choosing between setup and login -->
          <div v-if="authFormsPending" class="space-y-3.5" aria-hidden="true">
            <div class="h-11 rounded-[10px] bg-[var(--bg-surface-1)]/60 animate-pulse" />
            <div class="h-11 rounded-[10px] bg-[var(--bg-surface-2)]/70 animate-pulse" />
          </div>

          <!-- Local First-Run Setup Form -->
          <FirstRunSetupForm
            v-else-if="inFirstRunMode && authFormEligible"
            :mode="mode"
            :disabled="serverBusy"
            @completed="onFirstRunCompleted"
            @switch-login="useStandardLogin = true; error = ''"
          />

          <!-- Access Password Form -->
          <form v-else-if="authFormEligible" class="space-y-3.5" @submit.prevent="onSubmit">
            <label class="block space-y-2 text-xs font-medium text-[var(--text-secondary)]">
              <span>{{ t('accessPassword') }}</span>
              <div class="relative">
                <input
                  v-model="password"
                  :type="showPassword ? 'text' : 'password'"
                  autocomplete="current-password"
                  :autofocus="!standalone"
                  :placeholder="t('accessPasswordPlaceholder')"
                  class="h-11 w-full rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/75 pl-3.5 pr-10 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--accent-border)] focus:bg-[var(--bg-surface-1)] transition-colors"
                />
                <button
                  type="button"
                  class="absolute right-2.5 top-1/2 -translate-y-1/2 h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer"
                  :aria-label="showPassword ? t('hidePassword') : t('showPassword')"
                  @click="showPassword = !showPassword"
                >
                  <EyeOff v-if="showPassword" class="h-4 w-4" />
                  <Eye v-else class="h-4 w-4" />
                </button>
              </div>
            </label>

            <button
              type="submit"
              :disabled="busy || serverBusy"
              class="h-11 w-full rounded-[10px] text-sm font-semibold tracking-wide cursor-pointer transition-all disabled:opacity-50"
              :class="mode === 'dark'
                ? 'bg-[var(--auth-cta-on-dark-bg)] text-[var(--auth-cta-on-dark-fg)] hover:bg-white'
                : 'bg-[var(--auth-cta-on-light-bg)] text-[var(--auth-cta-on-light-fg)] hover:bg-[var(--auth-cta-on-light-hover)]'"
            >
              {{ busy ? t('validating') : t('enter') }}
            </button>
          </form>

          <div v-if="firstRunEligible && !inFirstRunMode" class="mt-3 text-center">
            <button
              type="button"
              class="text-xs text-[var(--text-muted)] hover:text-[var(--accent-strong)] cursor-pointer"
              @click="useStandardLogin = false; error = ''"
            >
              {{ t('firstRunSwitchToSetup') }}
            </button>
          </div>

          <p v-if="error" class="mt-3 rounded-lg bg-[var(--danger-soft)] border border-[color-mix(in_srgb,var(--danger)_30%,transparent)] px-3 py-2 text-xs text-[var(--danger)]">
            {{ error }}
          </p>

          <!-- Help & Forgot Password Links -->
          <div class="mt-4.5 flex items-center justify-between gap-3">
            <AccessPasswordHelp />
            <button
              type="button"
              class="text-xs font-medium text-[var(--text-muted)] hover:text-[var(--accent-strong)] transition-colors cursor-pointer"
              :aria-expanded="showForgotHint"
              @click="showForgotHint = !showForgotHint"
            >
              {{ t('forgotPassword') }}
            </button>
          </div>

          <div
            v-if="showForgotHint"
            class="mt-3.5 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/75 p-3.5 space-y-1.5 text-xs leading-relaxed text-[var(--text-secondary)]"
          >
            <p>
              {{ t('firstPasswordHintBefore') }}
              <code class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] font-mono text-[11px] text-[var(--accent-strong)]">data/access_token.txt</code>{{ t('firstPasswordHintAfter') }}
            </p>
            <p>
              {{ t('resetPasswordHintBefore') }}
              <code class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] font-mono text-[11px] text-[var(--accent-strong)]">data/reset_access_password.txt</code>{{ t('resetPasswordHintAfter') }}
            </p>
          </div>
        </section>

        <!-- Clean Footer Directly Below Login Column: Tagline + Language Switcher -->
        <footer class="w-full max-w-[348px] mx-auto pt-4 border-t border-[var(--border-subtle)] flex items-center justify-between gap-3 text-xs text-[var(--text-muted)]">
          <span class="truncate">{{ t('projectTagline') }}</span>
          <label class="inline-flex items-center shrink-0" :aria-label="t('language')">
            <select
              v-model="locale"
              class="bg-transparent text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)] outline-none cursor-pointer py-1"
            >
              <option v-for="opt in localeOptions" :key="opt.value" :value="opt.value" class="bg-[var(--bg-surface-1)] text-[var(--text-primary)]">
                {{ opt.label }}
              </option>
            </select>
          </label>
        </footer>
      </div>
    </div>
  </main>
</template>
