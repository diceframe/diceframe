<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronDown, Clock, Minus, Plus, Search, Trash2 } from 'lucide-vue-next'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'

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

const props = defineProps<{
  gameKey: string
  readonly?: boolean
}>()

const { t } = useAppLocale()
const expanded = ref(false)
const clocks = ref<TableClock[]>([])
const clues = ref<TableClue[]>([])
const newClockTitle = ref('')
const newClockSegments = ref(4)
const newClueText = ref('')
const clueFilter = ref<'all' | 'open' | 'verified' | 'misleading'>('all')

const storageKey = computed(() => `diceframe_table_tools_v1:${props.gameKey || 'default'}`)

function loadState() {
  newClockTitle.value = ''
  newClueText.value = ''
  clueFilter.value = 'all'
  if (!props.gameKey) {
    clocks.value = []
    clues.value = []
    return
  }
  try {
    const raw = JSON.parse(localStorage.getItem(storageKey.value) || 'null') as { clocks?: unknown; clues?: unknown } | null
    clocks.value = Array.isArray(raw?.clocks)
      ? raw.clocks
        .filter((x): x is TableClock => Boolean(x && typeof x === 'object' && typeof (x as TableClock).title === 'string'))
        .slice(0, 64)
        .map(item => {
          const segments = Math.max(2, Math.min(12, Math.floor(Number(item.segments) || 4)))
          const filled = Math.max(0, Math.min(segments, Math.floor(Number(item.filled) || 0)))
          return { id: String(item.id || `clk_${Math.random().toString(36).slice(2, 8)}`), title: item.title.slice(0, 120), filled, segments }
        })
      : []
    clues.value = Array.isArray(raw?.clues)
      ? raw.clues
        .filter((x): x is TableClue => Boolean(x && typeof x === 'object' && typeof (x as TableClue).text === 'string'))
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

function saveState() {
  if (!props.gameKey) return
  try {
    localStorage.setItem(storageKey.value, JSON.stringify({ clocks: clocks.value, clues: clues.value }))
  } catch { /* ignore */ }
}

watch(() => props.gameKey, loadState, { immediate: true })

const visibleClues = computed(() =>
  clueFilter.value === 'all' ? clues.value : clues.value.filter(c => c.status === clueFilter.value),
)

function addClock() {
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

function stepClock(id: string, delta: number) {
  if (props.readonly) return
  const item = clocks.value.find(c => c.id === id)
  if (!item) return
  item.filled = Math.max(0, Math.min(item.segments, item.filled + delta))
  saveState()
}

function removeClock(id: string) {
  if (props.readonly) return
  clocks.value = clocks.value.filter(c => c.id !== id)
  saveState()
}

function addClue() {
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

function cycleClue(id: string) {
  if (props.readonly) return
  const item = clues.value.find(c => c.id === id)
  if (!item) return
  item.status = item.status === 'open' ? 'verified' : item.status === 'verified' ? 'misleading' : 'open'
  saveState()
}

function setClueFilter(raw: string | number) {
  const value = String(raw)
  if (value === 'all' || value === 'open' || value === 'verified' || value === 'misleading') clueFilter.value = value
}

function removeClue(id: string) {
  if (props.readonly) return
  clues.value = clues.value.filter(c => c.id !== id)
  saveState()
}
</script>

<template>
  <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 overflow-hidden text-xs" data-testid="table-clocks-clues">
    <button
      type="button"
      class="w-full h-9 px-3 flex items-center justify-between font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer"
      @click="expanded = !expanded"
    >
      <span class="inline-flex items-center gap-1.5">
        <Clock class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('tableToolsTitle') }}</span>
      </span>
      <span class="inline-flex items-center gap-1.5 text-[11px] font-mono text-[var(--text-muted)]">
        <span>{{ clocks.length }} · {{ clues.length }}</span>
        <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="expanded ? 'rotate-180' : ''" />
      </span>
    </button>

    <div v-if="expanded" class="px-3 pb-3 pt-2 border-t border-[var(--border-subtle)] space-y-3">
      <!-- Progress Clocks -->
      <div class="space-y-2">
        <strong class="text-[11px] text-[var(--text-secondary)]">{{ t('progressClocksTitle') }}</strong>
        <div v-if="!readonly" class="flex gap-1.5">
          <DfInput
            v-model="newClockTitle"
            :placeholder="t('progressClockPlaceholder')"
            :aria-label="t('progressClockPlaceholder')"
            class="h-7 flex-1 min-w-0 rounded-lg px-2 text-xs"
            @keydown.enter.prevent="addClock"
          />
          <div class="w-16 shrink-0">
            <DfSelect
              size="xs"
              class="h-7 rounded-lg pl-1.5 text-xs"
              :aria-label="t('progressClockSegments')"
              :model-value="newClockSegments"
              @update:model-value="newClockSegments = Number($event)"
            >
              <option :value="4">4</option>
              <option :value="6">6</option>
              <option :value="8">8</option>
            </DfSelect>
          </div>
          <button
            type="button"
            :disabled="!newClockTitle.trim()"
            class="h-7 w-7 rounded-lg bg-[var(--accent)] text-[var(--accent-fg)] grid place-items-center disabled:opacity-40 cursor-pointer shrink-0"
            :aria-label="t('addProgressClock')"
            @click="addClock"
          >
            <Plus class="h-3.5 w-3.5" />
          </button>
        </div>

        <div v-if="clocks.length" class="space-y-1.5">
          <div v-for="clock in clocks" :key="clock.id" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2 space-y-1.5">
            <div class="flex items-center justify-between gap-2">
              <strong class="text-[var(--text-primary)] truncate">{{ clock.title }}</strong>
              <span class="font-mono text-[11px] text-[var(--accent-strong)] shrink-0">{{ clock.filled }} / {{ clock.segments }}</span>
            </div>
            <div class="grid gap-1 h-2" :style="{ gridTemplateColumns: `repeat(${clock.segments}, 1fr)` }">
              <span
                v-for="i in clock.segments"
                :key="i"
                class="rounded-sm transition-colors"
                :class="i <= clock.filled ? 'bg-[var(--accent)]' : 'bg-[var(--bg-surface-3)]'"
              />
            </div>
            <div v-if="!readonly" class="flex justify-end gap-1">
              <button type="button" :disabled="clock.filled <= 0" class="h-6 w-6 rounded border border-[var(--border-subtle)] grid place-items-center text-[var(--text-secondary)] disabled:opacity-40 cursor-pointer" @click="stepClock(clock.id, -1)" :aria-label="t('decreaseProgressClock', { title: clock.title })">
                <Minus class="h-3 w-3" />
              </button>
              <button type="button" :disabled="clock.filled >= clock.segments" class="h-6 w-6 rounded border border-[var(--border-subtle)] grid place-items-center text-[var(--text-secondary)] disabled:opacity-40 cursor-pointer" @click="stepClock(clock.id, 1)" :aria-label="t('increaseProgressClock', { title: clock.title })">
                <Plus class="h-3 w-3" />
              </button>
              <button type="button" class="h-6 w-6 rounded border border-[var(--border-subtle)] grid place-items-center text-[var(--danger)] cursor-pointer" @click="removeClock(clock.id)" :aria-label="t('removeProgressClock')">
                <Trash2 class="h-3 w-3" />
              </button>
            </div>
          </div>
        </div>
        <p v-else class="text-[11px] text-[var(--text-muted)]">{{ t('progressClockEmpty') }}</p>
      </div>

      <!-- Clue Board -->
      <div class="space-y-2 pt-2 border-t border-[var(--border-subtle)]/70">
        <div class="flex items-center justify-between gap-2">
          <strong class="inline-flex items-center gap-1 text-[11px] text-[var(--text-secondary)]">
            <Search class="h-3 w-3 text-[var(--accent-strong)]" />
            <span>{{ t('clueBoardTitle') }}</span>
          </strong>
          <div class="w-32 shrink-0">
            <DfSelect
              size="xs"
              class="h-6 rounded-md pl-1.5 text-[10.5px]"
              :aria-label="t('clueBoardTitle')"
              :model-value="clueFilter"
              @update:model-value="setClueFilter"
            >
              <option value="all">{{ t('all') }}</option>
              <option value="open">{{ t('clueStatusOpen') }}</option>
              <option value="verified">{{ t('clueStatusVerified') }}</option>
              <option value="misleading">{{ t('clueStatusMisleading') }}</option>
            </DfSelect>
          </div>
        </div>
        <div v-if="!readonly" class="flex gap-1.5">
          <DfInput
            v-model="newClueText"
            :placeholder="t('cluePlaceholder')"
            :aria-label="t('cluePlaceholder')"
            class="h-7 flex-1 min-w-0 rounded-lg px-2 text-xs"
            @keydown.enter.prevent="addClue"
          />
          <button
            type="button"
            :disabled="!newClueText.trim()"
            class="h-7 w-7 rounded-lg bg-[var(--accent)] text-[var(--accent-fg)] grid place-items-center disabled:opacity-40 cursor-pointer shrink-0"
            :aria-label="t('addClue')"
            @click="addClue"
          >
            <Plus class="h-3.5 w-3.5" />
          </button>
        </div>

        <div v-if="visibleClues.length" class="space-y-1.5">
          <div
            v-for="clue in visibleClues"
            :key="clue.id"
            class="rounded-lg border bg-[var(--bg-surface-1)] p-2 space-y-1"
            :class="clue.status === 'verified' ? 'border-[var(--success)]/50' : clue.status === 'misleading' ? 'border-[var(--border-subtle)] opacity-70' : 'border-[var(--border-subtle)]'"
          >
            <p class="text-[var(--text-primary)] leading-snug" :class="clue.status === 'misleading' ? 'line-through' : ''">{{ clue.text }}</p>
            <div class="flex items-center justify-end gap-1.5">
              <button
                type="button"
                :disabled="readonly"
                class="px-2 py-0.5 rounded border border-[var(--border-subtle)] text-[10.5px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer"
                @click="cycleClue(clue.id)"
              >
                {{ clue.status === 'open' ? t('clueStatusOpen') : clue.status === 'verified' ? t('clueStatusVerified') : t('clueStatusMisleading') }}
              </button>
              <button v-if="!readonly" type="button" class="text-[var(--danger)] cursor-pointer" @click="removeClue(clue.id)" :aria-label="t('removeClue')">
                <Trash2 class="h-3 w-3" />
              </button>
            </div>
          </div>
        </div>
        <p v-else class="text-[11px] text-[var(--text-muted)]">{{ t('clueBoardEmpty') }}</p>
      </div>
    </div>
  </section>
</template>
