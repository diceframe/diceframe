<script setup lang="ts">
import { onMounted } from 'vue'
import { Image as ImageIcon, Moon, RotateCcw, Sun, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import PluginThemesPicker from '@/components/common/PluginThemesPicker.vue'
import { pluginsApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { type BackgroundSlot, type PluginThemeEntry, useThemeState } from '@/lib/theme'
import { useToastStore } from '@/stores/useToastStore'

const { locale, t, options: localeOptions } = useAppLocale()
const {
  mode, skin, ornaments, effects, pluginThemes, skins, previews, customFlags, backgroundOptions,
  selectedPresets, backgroundPresets, setThemeMode, setSkin, setOrnaments, setEffects,
  setPluginThemesCatalog, setBackgroundImage, selectBackgroundPreset, resetBackgroundImage, resetAllBackgroundImages,
} = useThemeState()
const toast = useToastStore()

async function onBgPick(slot: BackgroundSlot, e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    await setBackgroundImage(slot, file)
    toast.success(t('backgroundUpdated'))
  } catch (err) {
    if (err instanceof Error && err.message === 'image-too-large') {
      toast.error(t('backgroundTooLarge'))
    } else {
      toast.error(errorMessage(err))
    }
  }
}

onMounted(() => {
  void pluginsApi.themes().then(r => {
    setPluginThemesCatalog((r.themes || []) as PluginThemeEntry[])
  }).catch(() => {})
})
</script>

<template>
  <!-- APPEARANCE, VISUAL PREFS, BACKGROUNDS (INCL. LOGIN) & LANGUAGE -->
  <div class="space-y-5">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-5">
      <div class="space-y-2.5">
        <h3 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('appearanceMode') }}</h3>
        <div class="grid grid-cols-2 gap-3">
          <button type="button" class="p-3.5 rounded-xl border text-left space-y-2.5 cursor-pointer transition-colors" :class="mode === 'dark' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'" @click="setThemeMode('dark')">
            <div class="h-12 rounded-lg bg-[var(--appearance-swatch-dark-bg)] border border-white/10 p-2 flex gap-1.5 overflow-hidden">
              <span class="w-4 rounded bg-white/10 h-full" />
              <span class="flex-1 flex flex-col gap-1">
                <span class="h-2 w-2/3 rounded bg-amber-300/65" />
                <span class="h-1.5 w-full rounded bg-white/15" />
                <span class="h-1.5 w-4/5 rounded bg-white/10" />
              </span>
            </div>
            <div class="flex items-center gap-2">
              <Moon class="h-3.5 w-3.5 text-amber-300" />
              <strong class="text-[13px] font-semibold text-[var(--text-primary)]">{{ t('darkMode') }}</strong>
            </div>
          </button>
          <button type="button" class="p-3.5 rounded-xl border text-left space-y-2.5 cursor-pointer transition-colors" :class="mode === 'light' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'" @click="setThemeMode('light')">
            <div class="h-12 rounded-lg bg-[var(--appearance-swatch-light-bg)] border border-amber-900/15 p-2 flex gap-1.5 overflow-hidden">
              <span class="w-4 rounded bg-amber-900/10 h-full" />
              <span class="flex-1 flex flex-col gap-1">
                <span class="h-2 w-2/3 rounded bg-amber-700/70" />
                <span class="h-1.5 w-full rounded bg-slate-400/40" />
                <span class="h-1.5 w-4/5 rounded bg-slate-400/25" />
              </span>
            </div>
            <div class="flex items-center gap-2">
              <Sun class="h-3.5 w-3.5 text-amber-600" />
              <strong class="text-[13px] font-semibold text-[var(--text-primary)]">{{ t('lightMode') }}</strong>
            </div>
          </button>
        </div>
      </div>

      <div class="space-y-2.5">
        <h3 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('appearanceColor') }}</h3>
        <div class="grid grid-cols-2 sm:grid-cols-3 gap-3">
          <button
            v-for="s in skins"
            :key="s.id"
            type="button"
            class="p-3 rounded-xl border text-left space-y-1.5 cursor-pointer transition-colors"
            :class="skin === s.id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'"
            @click="setSkin(s.id)"
          >
            <span class="flex gap-1.5">
              <i v-for="c in s.swatches" :key="c" class="h-3.5 w-3.5 rounded-full border border-white/20 block" :style="{ background: c }" />
            </span>
            <strong class="block text-xs font-semibold text-[var(--text-primary)]">{{ t(s.nameKey) }}</strong>
            <small class="block text-[11px] text-[var(--text-muted)] line-clamp-1">{{ t(s.descKey) }}</small>
          </button>
        </div>
      </div>

      <!-- Pure-Frontend Craft Controls (Ornaments / Effects) -->
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2 border-t border-[var(--border-subtle)]">
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 flex items-center justify-between gap-2">
          <span class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('ornamentsLabel') }}</span>
          <DfSwitch :model-value="ornaments" @update:model-value="setOrnaments" />
        </div>
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-2">
          <span class="block text-xs font-semibold text-[var(--text-secondary)]">{{ t('effectsLabel') }}</span>
          <div class="grid grid-cols-2 gap-1.5">
            <button type="button" class="h-7 rounded-lg text-xs cursor-pointer" :class="effects === 'full' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="setEffects('full')">{{ t('effectsFull') }}</button>
            <button type="button" class="h-7 rounded-lg text-xs cursor-pointer" :class="effects === 'low' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="setEffects('low')">{{ t('effectsLow') }}</button>
          </div>
        </div>
      </div>

      <div class="space-y-2.5 pt-2 border-t border-[var(--border-subtle)]">
        <h3 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('language') }}</h3>
        <div class="flex flex-wrap gap-2">
          <button
            v-for="opt in localeOptions"
            :key="opt.value"
            type="button"
            class="h-8 px-3 rounded-lg border text-xs font-medium cursor-pointer"
            :class="locale === opt.value
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
            @click="locale = opt.value"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>

      <!-- Installed Plugin Themes -->
      <div v-if="pluginThemes.length" class="pt-2 border-t border-[var(--border-subtle)]">
        <PluginThemesPicker :themes="pluginThemes" variant="pills" show-heading />
      </div>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
      <div class="flex items-center justify-between gap-3">
        <div>
          <h3 class="text-sm font-semibold text-[var(--text-primary)] inline-flex items-center gap-1.5">
            <ImageIcon class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('appearanceBackgrounds') }}</span>
          </h3>
          <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ t('appearanceBackgroundsHint') }}</p>
        </div>
        <DfButton size="xs" @click="resetAllBackgroundImages">
          <RotateCcw class="h-3.5 w-3.5" />
          <span>{{ t('resetAllBackgrounds') }}</span>
        </DfButton>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        <article v-for="opt in backgroundOptions" :key="opt.id" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] overflow-hidden flex flex-col">
          <div class="h-24 bg-cover bg-center p-2 flex justify-end items-start" :style="{ backgroundImage: `url('${previews[opt.id]}')` }">
            <span class="px-2 py-0.5 rounded-full bg-black/70 text-[10px] text-slate-200">
              {{ customFlags[opt.id] ? t('localCustomImage') : t('builtin') }}
            </span>
          </div>
          <div class="px-3 pt-2.5 pb-1 flex items-center gap-1.5 overflow-x-auto df-no-scrollbar">
            <button
              v-for="preset in backgroundPresets[opt.id]"
              :key="preset.id"
              type="button"
              class="h-9 w-14 shrink-0 rounded-md border bg-cover bg-center cursor-pointer transition-opacity"
              :class="selectedPresets[opt.id] === preset.id && !customFlags[opt.id] ? 'border-[var(--accent-border)] ring-1 ring-[var(--accent-border)] opacity-100' : 'border-[var(--border-subtle)] opacity-75 hover:opacity-100'"
              :title="t(preset.labelKey)"
              :aria-label="`${t(opt.titleKey)} · ${t(preset.labelKey)}`"
              :aria-pressed="selectedPresets[opt.id] === preset.id && !customFlags[opt.id]"
              :data-testid="`background-preset-${opt.id}-${preset.id}`"
              :style="{ backgroundImage: `url('${preset.thumb}')` }"
              @click="selectBackgroundPreset(opt.id, preset.id)"
            />
          </div>
          <div class="p-3 flex-1 flex flex-col justify-between gap-2">
            <div>
              <strong class="block text-xs font-semibold text-[var(--text-primary)]">{{ t(opt.titleKey) }}</strong>
              <small class="text-[11px] text-[var(--text-muted)]">{{ t(opt.descKey) }}</small>
            </div>
            <div class="flex items-center gap-1.5">
              <label class="inline-flex items-center gap-1 h-7 px-2.5 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface-1)] text-[11.5px] font-medium text-[var(--text-primary)] cursor-pointer hover:border-[var(--accent-border)]">
                <Upload class="h-3 w-3" />
                <span>{{ t('chooseImage') }}</span>
                <input type="file" accept="image/jpeg,image/png,image/webp,image/avif" class="hidden" @change="onBgPick(opt.id, $event)" />
              </label>
              <DfButton v-if="customFlags[opt.id] || selectedPresets[opt.id] !== backgroundPresets[opt.id][0]?.id" size="xs" variant="ghost" @click="resetBackgroundImage(opt.id)">{{ t('reset') }}</DfButton>
            </div>
          </div>
        </article>
      </div>
    </section>
  </div>
</template>
