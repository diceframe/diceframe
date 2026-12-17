<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { Moon, Palette, Sun, X } from 'lucide-vue-next'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { useAppLocale } from '@/lib/i18n'
import { useThemeState } from '@/lib/theme'

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: [] }>()

const router = useRouter()
const { t } = useAppLocale()
const { mode, skin, iconStyle, ornaments, effects, skins, setThemeMode, setSkin, setIconStyle, setOrnaments, setEffects } = useThemeState()

function onKey(e: KeyboardEvent) {
  if (props.open && e.key === 'Escape') emit('close')
}

onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="fixed inset-0 z-50 flex justify-end">
      <div class="fixed inset-0 bg-black/45" @click="emit('close')" />
      <aside class="df-liquid-glass relative z-10 w-[340px] max-w-[92vw] h-full flex flex-col overflow-hidden border-l border-[var(--border-default)]">
        <header class="h-13 px-4 border-b border-[var(--border-subtle)] flex items-center justify-between">
          <span class="inline-flex items-center gap-2 text-sm font-bold text-[var(--text-primary)]">
            <Palette class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('visualAppearanceDrawer') }}</span>
          </span>
          <button type="button" class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer" @click="emit('close')">
            <X class="h-4 w-4" />
          </button>
        </header>

        <div class="flex-1 overflow-y-auto p-4 space-y-5">
          <div class="space-y-2">
            <span class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('appearanceMode') }}</span>
            <div class="grid grid-cols-2 gap-2">
              <button type="button" class="h-10 rounded-xl border text-xs font-semibold inline-flex items-center justify-center gap-1.5 cursor-pointer" :class="mode === 'dark' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'" @click="setThemeMode('dark')">
                <Moon class="h-3.5 w-3.5" /><span>{{ t('darkMode') }}</span>
              </button>
              <button type="button" class="h-10 rounded-xl border text-xs font-semibold inline-flex items-center justify-center gap-1.5 cursor-pointer" :class="mode === 'light' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'" @click="setThemeMode('light')">
                <Sun class="h-3.5 w-3.5" /><span>{{ t('lightMode') }}</span>
              </button>
            </div>
          </div>

          <div class="space-y-2">
            <span class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('appearanceColor') }}</span>
            <div class="grid grid-cols-2 gap-2">
              <button
                v-for="s in skins"
                :key="s.id"
                type="button"
                class="p-2.5 rounded-xl border text-left space-y-1.5 cursor-pointer transition-colors"
                :class="skin === s.id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'"
                @click="setSkin(s.id)"
              >
                <span class="flex gap-1">
                  <i v-for="c in s.swatches" :key="c" class="h-3 w-3 rounded-full border border-white/20 block" :style="{ background: c }" />
                </span>
                <strong class="block text-xs font-semibold text-[var(--text-primary)]">{{ t(s.nameKey) }}</strong>
              </button>
            </div>
          </div>

          <div class="space-y-2.5 pt-2 border-t border-[var(--border-subtle)]">
            <div class="flex items-center justify-between text-xs">
              <span class="font-medium text-[var(--text-secondary)]">{{ t('ornamentsLabel') }}</span>
              <DfSwitch :model-value="ornaments" @update:model-value="setOrnaments" />
            </div>
            <div class="space-y-1.5">
              <span class="block text-xs font-medium text-[var(--text-secondary)]">{{ t('iconStyleLabel') }}</span>
              <div class="grid grid-cols-2 gap-1.5">
                <button type="button" class="h-8 rounded-lg border text-xs cursor-pointer" :class="iconStyle === 'etched' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)]'" @click="setIconStyle('etched')">{{ t('iconEtched') }}</button>
                <button type="button" class="h-8 rounded-lg border text-xs cursor-pointer" :class="iconStyle === 'painterly' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)]'" @click="setIconStyle('painterly')">{{ t('iconPainterly') }}</button>
              </div>
            </div>
            <div class="space-y-1.5">
              <span class="block text-xs font-medium text-[var(--text-secondary)]">{{ t('effectsLabel') }}</span>
              <div class="grid grid-cols-2 gap-1.5">
                <button type="button" class="h-8 rounded-lg border text-xs cursor-pointer" :class="effects === 'full' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)]'" @click="setEffects('full')">{{ t('effectsFull') }}</button>
                <button type="button" class="h-8 rounded-lg border text-xs cursor-pointer" :class="effects === 'low' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)]'" @click="setEffects('low')">{{ t('effectsLow') }}</button>
              </div>
            </div>
          </div>
        </div>

        <footer class="p-3.5 border-t border-[var(--border-subtle)]">
          <button
            type="button"
            class="w-full h-9 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] text-xs font-semibold text-[var(--accent-strong)] cursor-pointer hover:brightness-110"
            @click="emit('close'); router.push('/settings?section=appearance')"
          >
            {{ t('appearanceBackgrounds') }} →
          </button>
        </footer>
      </aside>
    </div>
  </Teleport>
</template>
