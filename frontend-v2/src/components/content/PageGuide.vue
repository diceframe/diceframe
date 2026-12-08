<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import { NIcon } from 'naive-ui'
import { InformationCircleOutline } from '@vicons/ionicons5'
import { useLocale } from '@/composables/useLocale'
import type { MessageKey } from '@/i18n'
import { pageGuideCopy, type PageGuideId } from '@/features/onboarding/pageGuideCopy'

const props = withDefaults(defineProps<{ guideId: PageGuideId; dense?: boolean }>(), {
  dense: false,
})

const { locale, t } = useLocale()
const copy = computed(() => pageGuideCopy(locale.value))
const panelId = `page-guide-${useId()}`

const open = ref(false)
const query = ref('')
const root = ref<HTMLElement | null>(null)
const panel = ref<HTMLElement | null>(null)
const searchInput = ref<HTMLInputElement | null>(null)
const panelStyle = ref<Record<string, string>>({})

function positionPanel(): void {
  if (!root.value) return
  const rect = root.value.getBoundingClientRect()
  const width = Math.min(370, window.innerWidth - 24)
  const left = Math.min(Math.max(12, rect.right - width), window.innerWidth - width - 12)
  const top = Math.min(rect.bottom + 8, window.innerHeight - 96)
  panelStyle.value = {
    position: 'fixed',
    top: `${Math.max(8, top)}px`,
    left: `${Math.max(8, left)}px`,
    right: 'auto',
    bottom: 'auto',
    width: `${width}px`,
  }
}

// Page labels reuse the navigation copy, so the search can name where an answer
// lives without adding per-page translations.
const PAGE_LABEL_KEYS: Record<PageGuideId, MessageKey> = {
  characters: 'navCharacters',
  library: 'navContentLibrary',
  creator: 'navCreator',
  worlds: 'navWorlds',
  adventures: 'navAdventures',
  modules: 'navModules',
  lorebook: 'navLorebook',
  rules: 'navRules',
  memory: 'navMemory',
  logs: 'navLogs',
  plugins: 'navPlugins',
  settings: 'navSettings',
  create: 'createAdventure',
}

interface ResultItem {
  id: PageGuideId
  page: string
  title: string
  text: string
}

const allEntries = computed<ResultItem[]>(() => (
  (Object.keys(copy.value.pages) as PageGuideId[]).flatMap(id => (
    copy.value.pages[id].map(item => ({
      id,
      page: t(PAGE_LABEL_KEYS[id]),
      title: item.title,
      text: item.text,
    }))
  ))
))

const results = computed<ResultItem[]>(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) {
    const page = t(PAGE_LABEL_KEYS[props.guideId])
    return copy.value.pages[props.guideId].map(item => ({
      id: props.guideId,
      page,
      title: item.title,
      text: item.text,
    }))
  }
  return allEntries.value
    .filter(item => `${item.page} ${item.title} ${item.text}`.toLowerCase().includes(q))
    .slice(0, 8)
})

function toggle(): void {
  open.value = !open.value
  if (!open.value) query.value = ''
}

function onDocPointer(event: PointerEvent): void {
  if (!open.value) return
  const target = event.target as Node
  if (root.value?.contains(target) || panel.value?.contains(target)) return
  open.value = false
}

function closeOnEscape(event: KeyboardEvent): void {
  if (event.key === 'Escape') open.value = false
}

watch(open, async (isOpen) => {
  if (isOpen) {
    document.addEventListener('pointerdown', onDocPointer)
    window.addEventListener('resize', positionPanel)
    window.addEventListener('scroll', positionPanel, true)
    window.addEventListener('keydown', closeOnEscape)
    await nextTick()
    positionPanel()
    searchInput.value?.focus()
  } else {
    document.removeEventListener('pointerdown', onDocPointer)
    window.removeEventListener('resize', positionPanel)
    window.removeEventListener('scroll', positionPanel, true)
    window.removeEventListener('keydown', closeOnEscape)
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onDocPointer)
  window.removeEventListener('resize', positionPanel)
  window.removeEventListener('scroll', positionPanel, true)
  window.removeEventListener('keydown', closeOnEscape)
})
</script>

<template>
  <div
    ref="root"
    class="page-guide"
    :class="{ 'is-dense': dense }"
    :data-guide-id="guideId"
    data-testid="page-guide"
    @keydown.esc.stop="open = false"
  >
    <button
      type="button"
      class="page-guide-toggle"
      :aria-expanded="open"
      :aria-controls="panelId"
      aria-haspopup="dialog"
      :aria-label="copy.label"
      :title="copy.label"
      data-testid="page-guide-toggle"
      @click="toggle"
    >
      <NIcon :component="InformationCircleOutline" aria-hidden="true" />
    </button>
    <Teleport to="body">
      <div
        v-if="open"
        ref="panel"
        :id="panelId"
        class="page-guide-panel"
        role="dialog"
        :aria-label="copy.label"
        :style="panelStyle"
        data-testid="page-guide-panel"
      >
        <div class="page-guide-head">
          <strong>{{ copy.label }}</strong>
        </div>
        <input
          ref="searchInput"
          v-model="query"
          type="search"
          class="page-guide-search"
          :placeholder="copy.searchPlaceholder"
          :aria-label="copy.searchPlaceholder"
        >
        <ul v-if="results.length" class="page-guide-list" data-testid="page-guide-items">
          <li v-for="item in results" :key="`${item.id}:${item.title}`">
            <div class="page-guide-item-head">
              <strong>{{ item.title }}</strong>
              <em v-if="query.trim()">{{ item.page }}</em>
            </div>
            <span>{{ item.text }}</span>
          </li>
        </ul>
        <p v-else class="page-guide-empty">{{ copy.noMatches }}</p>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.page-guide {
  position: relative;
  display: inline-flex;
  flex: none;
}

.page-guide-toggle {
  display: inline-grid;
  place-items: center;
  width: 30px;
  height: 30px;
  padding: 0;
  border: 1px solid var(--df-border-soft);
  border-radius: 999px;
  background: transparent;
  color: var(--df-text-muted);
  font-size: 16px;
  cursor: pointer;
  transition: color .16s ease, border-color .16s ease, background-color .16s ease;
}

.page-guide-toggle:hover,
.page-guide-toggle[aria-expanded="true"] {
  border-color: var(--df-interactive);
  background: color-mix(in srgb, var(--df-interactive) 9%, transparent);
  color: var(--df-interactive-strong);
}

.page-guide-toggle:focus-visible {
  outline: 2px solid var(--df-interactive);
  outline-offset: 2px;
}

.page-guide.is-dense .page-guide-toggle {
  width: 26px;
  height: 26px;
  font-size: 14px;
}

.page-guide-panel {
  position: fixed;
  z-index: 90;
  display: grid;
  gap: 8px;
  width: min(370px, calc(100vw - 32px));
  max-height: min(60vh, 460px);
  overflow: auto;
  padding: 12px;
  border: 1px solid color-mix(in srgb, var(--df-accent) 30%, var(--df-border-soft));
  border-radius: 10px;
  background: var(--df-surface-1);
  box-shadow: var(--df-shadow);
}

.page-guide-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.page-guide-head strong {
  color: var(--df-accent-strong);
  font-size: 13px;
}

.page-guide-search {
  width: 100%;
  min-height: 34px;
  padding: 0 10px;
  border: 1px solid var(--df-border-soft);
  border-radius: 8px;
  background: var(--df-control-bg);
  color: var(--df-text);
  font-size: 13px;
}

.page-guide-search:focus {
  border-color: var(--df-interactive);
  outline: none;
}

.page-guide-list {
  display: grid;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.page-guide-list li {
  display: grid;
  gap: 2px;
  padding: 8px 10px;
  border: 1px solid var(--df-border-soft);
  border-radius: 8px;
  background: color-mix(in srgb, var(--df-surface-2) 55%, transparent);
}

.page-guide-item-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.page-guide-item-head strong {
  color: var(--df-text);
  font-size: 12.5px;
}

.page-guide-item-head em {
  flex: none;
  padding: 1px 7px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--df-interactive) 12%, transparent);
  color: var(--df-interactive-strong);
  font-size: 10px;
  font-style: normal;
  font-weight: 600;
}

.page-guide-list li > span {
  color: var(--df-text-secondary);
  font-size: 12px;
  line-height: 1.5;
}

.page-guide-empty {
  margin: 2px 0 0;
  color: var(--df-text-muted);
  font-size: 12px;
}
</style>