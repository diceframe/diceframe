<script setup lang="ts">
import { computed, ref } from 'vue'
import { Check } from 'lucide-vue-next'
import BrandLogo from '@/components/BrandLogo.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { markLocaleChosen, i18n, useAppLocale, type AppLocale } from '@/lib/i18n'
import { LOGIN_DOOR_FALLBACK_IMAGE, loginDoorCopy, type LoginDoorScene } from './loginDoorCopy'
import { useLoginDoorCarousel } from '@/composables/useLoginDoorCarousel'

const emit = defineEmits<{ confirmed: [] }>()
const { locale, t, options } = useAppLocale()
const selected = ref<AppLocale>(locale.value)
const activeSceneId = ref('citadel')

const doorCopy = computed(() => loginDoorCopy(selected.value))
const activeScene = computed<LoginDoorScene>(
  () => doorCopy.value.scenes.find(scene => scene.id === activeSceneId.value) || doorCopy.value.scenes[0]!,
)
const failedSceneIds = ref<Record<string, boolean>>({})
function sceneImage(scene: LoginDoorScene): string {
  return failedSceneIds.value[scene.id] ? LOGIN_DOOR_FALLBACK_IMAGE : scene.image
}
function onSceneImageError(scene: LoginDoorScene) {
  if (scene.image === LOGIN_DOOR_FALLBACK_IMAGE || failedSceneIds.value[scene.id]) return
  failedSceneIds.value = { ...failedSceneIds.value, [scene.id]: true }
}

const { pausedByHover: scenesHovered, pausedByFocus: scenesFocused, stop } = useLoginDoorCarousel({
  builtinScenes: () => doorCopy.value.scenes,
  activeSceneId,
})

function pickScene(sceneId: string) {
  stop()
  activeSceneId.value = sceneId
}

function select(next: AppLocale) {
  selected.value = next
  i18n.global.locale.value = next
}

function confirm() {
  locale.value = selected.value
  markLocaleChosen()
  emit('confirmed')
}
</script>

<template>
  <main class="relative min-h-dvh w-full overflow-x-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]">
    <div class="grid min-h-dvh w-full grid-cols-1 lg:h-dvh lg:min-h-0 lg:grid-cols-[minmax(0,1.18fr)_minmax(440px,0.82fr)]">
      <aside
        class="relative hidden h-dvh overflow-hidden bg-[var(--auth-stage-bg)] lg:block"
        @mouseenter="scenesHovered = true"
        @mouseleave="scenesHovered = false"
        @focusin="scenesFocused = true"
        @focusout="scenesFocused = false"
      >
        <img
          v-for="scene in doorCopy.scenes"
          :key="scene.id"
          :src="sceneImage(scene)"
          alt=""
          class="absolute inset-0 h-full w-full object-cover transition-opacity duration-1000 ease-out motion-reduce:transition-none"
          :class="scene.id === activeScene.id ? 'opacity-100' : 'opacity-0'"
          :style="{ objectPosition: scene.focusPosition }"
          :aria-hidden="scene.id === activeScene.id ? undefined : 'true'"
          @error="onSceneImageError(scene)"
        />
        <div class="pointer-events-none absolute inset-0 bg-gradient-to-t from-[var(--overlay-scrim-deep)] via-black/25 to-black/35" />
        <div class="pointer-events-none absolute inset-y-0 right-0 w-40 bg-gradient-to-r from-transparent to-[var(--bg-canvas)]" />

        <div class="df-on-media relative z-10 flex h-full flex-col justify-between p-10 xl:p-14">
          <BrandLogo :size="34" :subtitle="t('projectTagline')" />

          <div class="max-w-2xl space-y-5">
            <p class="df-eyebrow text-white/75">{{ doorCopy.eyebrow }}</p>
            <h2 :key="activeScene.id" class="df-display text-4xl font-semibold leading-[1.15] tracking-tight text-white xl:text-5xl">
              {{ activeScene.title }}
            </h2>
            <p class="max-w-xl text-sm leading-relaxed text-white/75">
              {{ activeScene.description }}
            </p>
          </div>

          <div class="flex items-end justify-between gap-6">
            <div class="flex items-center gap-2.5">
              <button
                v-for="scene in doorCopy.scenes"
                :key="scene.id"
                type="button"
                class="group py-2 cursor-pointer"
                :aria-label="scene.tag"
                :aria-pressed="scene.id === activeScene.id"
                @click="pickScene(scene.id)"
              >
                <span
                  class="block h-[3px] rounded-full transition-all duration-300"
                  :class="scene.id === activeScene.id ? 'w-10 bg-white' : 'w-6 bg-white/30 group-hover:bg-white/60'"
                />
              </button>
            </div>
            <div class="text-right">
              <p class="text-[11px] font-semibold uppercase tracking-[0.22em] text-white/55">{{ activeScene.tag }}</p>
              <p class="mt-1 font-mono text-[11px] text-white/45">{{ activeScene.index }} / 0{{ doorCopy.scenes.length }}</p>
            </div>
          </div>
        </div>
      </aside>

      <section class="relative flex min-h-0 flex-col px-6 py-10 sm:px-12 lg:h-dvh lg:overflow-y-auto lg:px-14 xl:px-20">
        <div class="pointer-events-none absolute -top-20 right-0 h-72 w-72 rounded-full bg-[var(--ambient-orb-1)] blur-3xl lg:hidden" />

        <div class="relative z-10 mx-auto my-auto w-full max-w-[420px] lg:mx-0">
          <div class="mb-8 lg:hidden">
            <BrandLogo :size="34" :subtitle="t('projectTagline')" />
          </div>

          <header class="mb-8 space-y-3">
            <p class="df-eyebrow">{{ t('language') }}</p>
            <h1 class="df-display text-[30px] font-semibold leading-tight tracking-tight text-[var(--text-primary)]">
              {{ t('firstLaunchLanguageTitle') }}
            </h1>
            <p class="max-w-sm text-sm leading-relaxed text-[var(--text-muted)]">
              {{ t('firstLaunchLanguageDesc') }}
            </p>
          </header>

          <div class="space-y-2.5" role="radiogroup" :aria-label="t('language')">
            <button
              v-for="opt in options"
              :key="opt.value"
              type="button"
              role="radio"
              :aria-checked="selected === opt.value"
              class="group flex min-h-[62px] w-full items-center gap-4 rounded-2xl border px-4 py-3 text-left transition-all duration-200 cursor-pointer"
              :class="selected === opt.value
                ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] shadow-[0_10px_30px_-16px_var(--accent-glow)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/65 hover:border-[var(--border-strong)] hover:bg-[var(--bg-surface-2)]/75'"
              @click="select(opt.value)"
            >
              <span
                class="grid h-9 w-9 shrink-0 place-items-center rounded-xl border font-mono text-[11px] font-bold transition-colors"
                :class="selected === opt.value
                  ? 'border-[var(--accent-border)] bg-[var(--accent)] text-[var(--accent-fg)]'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
              >
                {{ opt.short }}
              </span>
              <span
                class="min-w-0 flex-1 text-[15px] font-semibold transition-colors"
                :class="selected === opt.value ? 'text-[var(--accent-strong)]' : 'text-[var(--text-primary)]'"
              >
                {{ opt.label }}
              </span>
              <span
                class="grid h-6 w-6 shrink-0 place-items-center rounded-full border transition-all"
                :class="selected === opt.value
                  ? 'border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-fg)]'
                  : 'border-[var(--border-default)] text-transparent group-hover:border-[var(--border-strong)]'"
              >
                <Check class="h-3.5 w-3.5" />
              </span>
            </button>
          </div>

          <DfButton
            variant="primary"
            size="lg"
            class="mt-7 w-full"
            data-testid="first-launch-language-confirm"
            @click="confirm"
          >
            {{ t('firstLaunchLanguageConfirm') }}
          </DfButton>
        </div>
      </section>
    </div>
  </main>
</template>
