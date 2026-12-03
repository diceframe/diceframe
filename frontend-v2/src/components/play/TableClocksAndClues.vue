<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useLocale } from '@/composables/useLocale'

interface TableClock {
  id: string
  title: string
  filled: number
  segments: number
}

interface TableClue {
  id: string
  text: string
  status: 'open' | 'verified' | 'misleading'
}

interface TableNotesPayload {
  clocks: TableClock[]
  clues: TableClue[]
}

const props = defineProps<{
  gameKey: string
  readonly?: boolean
}>()

const { t } = useLocale()
const clocks = ref<TableClock[]>([])
const clues = ref<TableClue[]>([])
const newClockTitle = ref('')
const newClockSegments = ref(4)
const newClueText = ref('')
const clueFilter = ref<'all' | 'open' | 'verified' | 'misleading'>('all')

const storageKey = computed(() => `diceframe_table_tools_v1:${props.gameKey || 'default'}`)

function safeStorage(): Storage | null {
  try {
    return typeof localStorage !== 'undefined' ? localStorage : null
  } catch {
    return null
  }
}

function loadState(): void {
  newClockTitle.value = ''
  newClueText.value = ''
  clueFilter.value = 'all'
  const storage = safeStorage()
  if (!storage || !props.gameKey) {
    clocks.value = []
    clues.value = []
    return
  }
  try {
    const raw = JSON.parse(storage.getItem(storageKey.value) || 'null') as Partial<TableNotesPayload> | null
    clocks.value = Array.isArray(raw?.clocks)
      ? raw!.clocks
          .filter((item): item is TableClock => Boolean(item) && typeof item === 'object' && typeof item.title === 'string')
          .slice(0, 64)
          .map(item => {
            const segments = Math.max(2, Math.min(12, Math.floor(Number(item.segments) || 4)))
            const filled = Math.max(0, Math.min(segments, Math.floor(Number(item.filled) || 0)))
            return { id: String(item.id || `clk_${Math.random().toString(36).slice(2, 8)}`), title: item.title.slice(0, 120), filled, segments }
          })
      : []
    clues.value = Array.isArray(raw?.clues)
      ? raw!.clues
          .filter((item): item is TableClue => Boolean(item) && typeof item === 'object' && typeof item.text === 'string')
          .slice(0, 200)
          .map(item => ({
            id: String(item.id || `clue_${Math.random().toString(36).slice(2, 8)}`),
            text: item.text.slice(0, 400),
            status: item.status === 'verified' || item.status === 'misleading' ? item.status : 'open',
          }))
      : []
  } catch {
    clocks.value = []
    clues.value = []
  }
}

function saveState(): void {
  const storage = safeStorage()
  if (!storage || !props.gameKey) return
  try {
    storage.setItem(storageKey.value, JSON.stringify({ clocks: clocks.value, clues: clues.value }))
  } catch {
    // 浏览器隐私模式或配额不足时不抛出未捕获异常
  }
}

watch(() => props.gameKey, loadState, { immediate: true })

const visibleClues = computed(() => (
  clueFilter.value === 'all' ? clues.value : clues.value.filter(item => item.status === clueFilter.value)
))

function addClock(): void {
  const title = newClockTitle.value.trim()
  if (!title || props.readonly) return
  clocks.value.push({
    id: `clk_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
    title,
    filled: 0,
    segments: Math.max(2, Math.min(12, Number(newClockSegments.value) || 4)),
  })
  newClockTitle.value = ''
  saveState()
}

function stepClock(id: string, delta: number): void {
  if (props.readonly) return
  const target = clocks.value.find(item => item.id === id)
  if (!target) return
  target.filled = Math.max(0, Math.min(target.segments, target.filled + delta))
  saveState()
}

function removeClock(id: string): void {
  if (props.readonly) return
  clocks.value = clocks.value.filter(item => item.id !== id)
  saveState()
}

function addClue(): void {
  const text = newClueText.value.trim()
  if (!text || props.readonly) return
  clues.value.unshift({
    id: `clue_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
    text,
    status: 'open',
  })
  newClueText.value = ''
  saveState()
}

function cycleClueStatus(id: string): void {
  if (props.readonly) return
  const target = clues.value.find(item => item.id === id)
  if (!target) return
  target.status = target.status === 'open' ? 'verified' : target.status === 'verified' ? 'misleading' : 'open'
  saveState()
}

function removeClue(id: string): void {
  if (props.readonly) return
  clues.value = clues.value.filter(item => item.id !== id)
  saveState()
}
</script>

<template>
  <details class="table-clocks-clues" data-testid="table-clocks-clues">
    <summary>
      <strong>{{ t('tableToolsTitle') }}</strong>
      <small>{{ clocks.length }} · {{ clues.length }}</small>
    </summary>

    <section class="table-tool-block">
      <h4>{{ t('progressClocksTitle') }}</h4>
      <div v-if="!readonly" class="tool-add-row">
        <input v-model="newClockTitle" :placeholder="t('progressClockPlaceholder')" @keydown.enter.prevent="addClock" />
        <select v-model.number="newClockSegments" :aria-label="t('progressClockSegments')">
          <option :value="4">4</option>
          <option :value="6">6</option>
          <option :value="8">8</option>
        </select>
        <button type="button" :disabled="!newClockTitle.trim()" @click="addClock">＋</button>
      </div>
      <ul v-if="clocks.length" class="clock-list">
        <li v-for="clock in clocks" :key="clock.id" class="clock-item">
          <div class="clock-head">
            <strong>{{ clock.title }}</strong>
            <span>{{ clock.filled }} / {{ clock.segments }}</span>
          </div>
          <div class="clock-bar" :style="{ gridTemplateColumns: `repeat(${clock.segments}, 1fr)` }">
            <i v-for="idx in clock.segments" :key="idx" :class="{ filled: idx <= clock.filled }" />
          </div>
          <div v-if="!readonly" class="clock-actions">
            <button type="button" :disabled="clock.filled <= 0" @click="stepClock(clock.id, -1)">−1</button>
            <button type="button" :disabled="clock.filled >= clock.segments" @click="stepClock(clock.id, 1)">+1</button>
            <button type="button" class="danger-link" @click="removeClock(clock.id)">×</button>
          </div>
        </li>
      </ul>
      <p v-else class="tool-empty">{{ t('progressClockEmpty') }}</p>
    </section>

    <section class="table-tool-block">
      <div class="clue-head">
        <h4>{{ t('clueBoardTitle') }}</h4>
        <select v-model="clueFilter" :aria-label="t('clueBoardTitle')">
          <option value="all">{{ t('voiceFilterAll') }}</option>
          <option value="open">{{ t('clueStatusOpen') }}</option>
          <option value="verified">{{ t('clueStatusVerified') }}</option>
          <option value="misleading">{{ t('clueStatusMisleading') }}</option>
        </select>
      </div>
      <div v-if="!readonly" class="tool-add-row">
        <input v-model="newClueText" :placeholder="t('cluePlaceholder')" @keydown.enter.prevent="addClue" />
        <button type="button" :disabled="!newClueText.trim()" @click="addClue">＋</button>
      </div>
      <ul v-if="visibleClues.length" class="clue-list">
        <li v-for="clue in visibleClues" :key="clue.id" :class="['clue-item', `is-${clue.status}`]">
          <span>{{ clue.text }}</span>
          <div class="clue-actions">
            <button type="button" :disabled="readonly" @click="cycleClueStatus(clue.id)">
              {{ clue.status === 'open' ? t('clueStatusOpen') : clue.status === 'verified' ? t('clueStatusVerified') : t('clueStatusMisleading') }}
            </button>
            <button v-if="!readonly" type="button" class="danger-link" @click="removeClue(clue.id)">×</button>
          </div>
        </li>
      </ul>
      <p v-else class="tool-empty">{{ t('clueBoardEmpty') }}</p>
    </section>
  </details>
</template>

<style scoped>
.table-clocks-clues { border: 1px solid var(--df-border-soft); border-radius: 12px; padding: .6rem .75rem; background: var(--df-surface-2); display: grid; gap: .65rem; }
.table-clocks-clues > summary { display: flex; justify-content: space-between; align-items: center; cursor: pointer; font-size: .85rem; }
.table-tool-block { display: grid; gap: .45rem; padding-top: .45rem; border-top: 1px solid var(--df-border-soft); }
.table-tool-block h4 { margin: 0; font-size: .8rem; color: var(--df-text-secondary); }
.tool-add-row { display: flex; flex-wrap: wrap; gap: .35rem; }
.tool-add-row input { flex: 1 1 140px; min-width: 0; padding: 4px 8px; border: 1px solid var(--df-border-soft); border-radius: 7px; background: var(--df-control-bg); color: var(--df-text); font-size: .8rem; }
.tool-add-row select, .tool-add-row button { padding: 4px 8px; border: 1px solid var(--df-border-soft); border-radius: 7px; background: var(--df-surface-1); color: var(--df-text); cursor: pointer; font-size: .78rem; }
.clock-list, .clue-list { list-style: none; margin: 0; padding: 0; display: grid; gap: .45rem; }
.clock-item, .clue-item { display: grid; gap: .3rem; padding: .45rem .55rem; border: 1px solid var(--df-border-soft); border-radius: 8px; background: var(--df-surface-1); font-size: .8rem; }
.clock-head, .clue-head { display: flex; justify-content: space-between; align-items: center; gap: .4rem; }
.clock-bar { display: grid; gap: 3px; height: 8px; }
.clock-bar i { display: block; border-radius: 3px; background: var(--df-border-soft); }
.clock-bar i.filled { background: var(--df-accent); }
.clock-actions, .clue-actions { display: flex; align-items: center; justify-content: flex-end; gap: .3rem; }
.clock-actions button, .clue-actions button { padding: 2px 7px; border: 1px solid var(--df-border-soft); border-radius: 6px; background: transparent; color: var(--df-text); font-size: .74rem; cursor: pointer; }
.clue-item.is-verified { border-color: color-mix(in srgb, var(--df-success, #15803d) 45%, var(--df-border-soft)); }
.clue-item.is-misleading { opacity: .75; text-decoration: line-through; }
.danger-link { color: var(--df-danger-strong, #b91c1c) !important; }
.tool-empty { margin: 0; font-size: .76rem; color: var(--df-text-muted); }
</style>
