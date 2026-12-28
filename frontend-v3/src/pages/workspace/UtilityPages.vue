<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Brain, Download, Edit3, FileText, RefreshCw, Search, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { gamesApi, systemApi } from '@/api/endpoints'
import { ApiError, errorMessage, getCurrentGameKey, setCurrentGameKey } from '@/api/client'
import { downloadBlob } from '@/lib/browser'
import type { LogEntry, MemoryEntry, PrivateMessage } from '@/api/types'
import { renderMarkdown } from '@/lib/markdown'
import { stripNarrativeTags } from '@/lib/ruleDisplay'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{ mode: 'memory' | 'logs' | 'legal'; document?: 'terms' | 'privacy' }>()
const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const toast = useToastStore()

const loading = ref(true)
const loaded = ref(false)
const loadError = ref('')
const saving = ref(false)

// Memory Vault state
const memories = ref<MemoryEntry[]>([])
const memTotal = ref(0)
const memSearch = ref('')
const memPage = ref(1)
const MEM_LIMIT = 30
const editingGameKey = ref('')
let loadSeq = 0
const editingMem = ref<{ id: string; entity: string; relation: string; value: string; confidence: number } | null>(null)

// Real Game Logs state (/logs)
const logTab = ref<'dialogue' | 'processing' | 'health'>('dialogue')
const logEntries = ref<LogEntry[]>([])
const logTotal = ref(0)
const logPage = ref(1)
const logPageSize = ref(20)
const healthEvents = ref<Array<Record<string, unknown>>>([])
const healthStatus = ref<Record<string, unknown>>({})
const whispers = ref<PrivateMessage[]>([])
const staleCleared = ref(false)

// Legal state
const legalTitle = ref('')
const legalContent = ref('')

const gameKey = computed(() => staleCleared.value ? '' : String(route.query.game || getCurrentGameKey() || ''))
const healthStatusChips = computed(() =>
  Object.entries(healthStatus.value || {}).map(([key, val]) => ({ key, val: String(val) })),
)

function isNotFound(err: unknown): boolean {
  return err instanceof ApiError && err.status === 404
}

function entryTagsSummary(entry: LogEntry): { hasTags: boolean; count: number; tags: string[] } {
  const raw = (entry.tags_summary || {}) as { has_tags?: boolean; count?: number; tags?: unknown[] }
  const tags = Array.isArray(raw.tags) ? raw.tags.map(v => String(v)) : []
  const count = Number(raw.count ?? tags.length)
  return { hasTags: Boolean(raw.has_tags || tags.length > 0), count, tags }
}
const memTotalPages = computed(() => Math.max(1, Math.ceil(memTotal.value / MEM_LIMIT)))
const logTotalPages = computed(() => Math.max(1, Math.ceil(logTotal.value / logPageSize.value)))

async function load() {
  const requestSeq = ++loadSeq
  const requestGame = gameKey.value
  const requestMode = props.mode
  const requestDocument = props.document
  const isCurrent = () => requestSeq === loadSeq && gameKey.value === requestGame && props.mode === requestMode && props.document === requestDocument
  loading.value = true
  loadError.value = ''
  try {
    if (props.mode === 'memory') {
      if (!requestGame) {
        memories.value = []
        memTotal.value = 0
        loaded.value = true
        return
      }
      const res = await gamesApi.memories(requestGame, {
        keyword: memSearch.value.trim() || undefined,
        limit: MEM_LIMIT,
        offset: (memPage.value - 1) * MEM_LIMIT,
      })
      if (!isCurrent()) return
      const list = res.memories || res.entries || []
      memories.value = list
      memTotal.value = Number(res.total ?? list.length)
      loaded.value = true
    } else if (props.mode === 'logs') {
      if (!requestGame) {
        logEntries.value = []
        healthEvents.value = []
        healthStatus.value = {}
        whispers.value = []
        loaded.value = true
        return
      }
      const [lg, hl, pl] = await Promise.allSettled([
        gamesApi.log(requestGame, logPage.value, logPageSize.value),
        gamesApi.health(requestGame, true),
        gamesApi.privateLog(requestGame),
      ])
      if (!isCurrent()) return
      const rejected404 = [lg, hl, pl].some(r => r.status === 'rejected' && isNotFound(r.reason))
      if (rejected404) {
        setCurrentGameKey('')
        staleCleared.value = true
        logEntries.value = []
        healthEvents.value = []
        healthStatus.value = {}
        whispers.value = []
        loaded.value = true
        return
      }
      if (lg.status === 'rejected' && hl.status === 'rejected' && pl.status === 'rejected') {
        throw lg.reason
      }
      if (lg.status === 'fulfilled') {
        logEntries.value = lg.value.log || []
        logTotal.value = Number(lg.value.total ?? logEntries.value.length)
      }
      if (hl.status === 'fulfilled') {
        healthEvents.value = hl.value.events || []
        const rawStatus = (hl.value as Record<string, unknown>).status
        healthStatus.value = rawStatus && typeof rawStatus === 'object' ? (rawStatus as Record<string, unknown>) : {}
      }
      if (pl.status === 'fulfilled') whispers.value = pl.value.messages || pl.value.private_log || pl.value.entries || []
      loaded.value = true
    } else if (props.mode === 'legal') {
      const doc = props.document || 'terms'
      const res = await systemApi.legal(doc, locale.value)
      if (!isCurrent()) return
      legalTitle.value = res.title || (doc === 'privacy' ? t('legalPrivacyTitle') : t('legalTermsTitle'))
      legalContent.value = res.markdown || res.content || ''
      loaded.value = true
    }
  } catch (err) {
    if (!isCurrent()) return
    if (isNotFound(err) && requestGame) {
      setCurrentGameKey('')
      staleCleared.value = true
      memories.value = []
      logEntries.value = []
      loaded.value = true
      return
    }
    loadError.value = errorMessage(err)
    toast.error(loadError.value)
  } finally {
    if (isCurrent()) loading.value = false
  }
}

function openEditMemory(m: MemoryEntry) {
  if (!m.id) return
  editingGameKey.value = gameKey.value
  editingMem.value = {
    id: m.id,
    entity: String(m.entity || m.title || ''),
    relation: String(m.relation || ''),
    value: String(m.value || m.content || m.text || m.summary || ''),
    confidence: Number(m.confidence ?? 0.8),
  }
}

async function saveMemoryEdit() {
  const edit = editingMem.value
  const editGame = editingGameKey.value
  // The edit session belongs to the game it was opened in; switching saves
  // must never target the newly selected save.
  if (!edit || !editGame || editGame !== gameKey.value) return
  saving.value = true
  try {
    await gamesApi.updateMemory(editGame, edit.id, {
      entity: edit.entity.trim(),
      relation: edit.relation.trim(),
      value: edit.value.trim(),
      confidence: Math.max(0, Math.min(1, Number(edit.confidence) || 0)),
    })
    if (gameKey.value !== editGame) return
    editingMem.value = null
    editingGameKey.value = ''
    toast.success(t('saved'))
    await load()
  } catch (err) {
    if (gameKey.value !== editGame) return
    if (isNotFound(err)) {
      setCurrentGameKey(''); staleCleared.value = true; memories.value = []; logEntries.value = []; editingMem.value = null; editingGameKey.value = ''
      return
    }
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}

async function deleteMemory(m: MemoryEntry) {
  const targetGame = gameKey.value
  if (!targetGame || !m.id) return
  const ok = await toast.confirm({
    title: t('delete'),
    content: String(m.entity || m.value || m.content || m.id).slice(0, 120),
    danger: true,
  })
  if (!ok || gameKey.value !== targetGame) return
  try {
    await gamesApi.deleteMemory(targetGame, m.id)
    if (gameKey.value !== targetGame) return
    toast.success(t('deleted'))
    await load()
  } catch (err) {
    if (gameKey.value !== targetGame) return
    if (isNotFound(err)) {
      setCurrentGameKey(''); staleCleared.value = true; memories.value = []; logEntries.value = []
      return
    }
    toast.error(errorMessage(err))
  }
}

function exportGameLogsJson() {
  const payload = {
    game_key: gameKey.value,
    exported_at: new Date().toISOString(),
    log: logEntries.value,
    health_events: healthEvents.value,
    private_whispers: whispers.value,
  }
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
  downloadBlob(blob, `${gameKey.value || 'game'}-logs.json`)
}

watch(logPageSize, () => { logPage.value = 1 })
watch(gameKey, () => {
  editingMem.value = null
  editingGameKey.value = ''
  memPage.value = 1
  logPage.value = 1
})
watch(() => [props.mode, props.document, gameKey.value, memPage.value, logPage.value, logPageSize.value], load)
onMounted(load)
</script>

<template>
  <DfPageShell
    :narrow="mode === 'legal'"
    :eyebrow="mode === 'memory' ? 'MEMORY VAULT' : mode === 'logs' ? 'SESSION ARCHIVE' : 'LEGAL'"
    :title="mode === 'memory' ? t('memoryVault') : mode === 'logs' ? t('gameDialogueLogs') : legalTitle || 'Legal'"
    :subtitle="gameKey && mode !== 'legal' ? gameKey : ''"
  >
    <template #actions>
      <DfButton v-if="mode === 'logs' && gameKey" size="sm" variant="primary" @click="exportGameLogsJson">
        <Download class="h-4 w-4" />
        <span>{{ t('export') }} JSON</span>
      </DfButton>
      <DfButton size="sm" :loading="loading" @click="load"><RefreshCw class="h-4 w-4" /><span>{{ t('refresh') }}</span></DfButton>
    </template>

    <DfLoadingState :loading="loading" :loaded="loaded" :error="loadError" variant="list" :count="5" @retry="load">
      <!-- MEMORY VAULT (with Search, Pagination, Edit Modal & Confirm Delete) -->
      <template v-if="mode === 'memory'">
        <div v-if="!gameKey" class="df-glass-panel rounded-2xl py-16 px-6 text-center space-y-3">
          <Brain class="h-8 w-8 mx-auto text-[var(--accent-strong)]" />
          <p class="text-sm font-semibold text-[var(--text-primary)]">{{ t('chooseSavePrompt') }}</p>
          <DfButton size="sm" variant="primary" @click="router.push('/overview')">{{ t('backToOverview') }}</DfButton>
        </div>
        <template v-else>
          <div class="df-glass-panel rounded-xl p-3 flex flex-wrap items-center gap-2">
            <div class="relative flex-1 min-w-[200px]">
              <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                v-model="memSearch"
                type="search"
                :placeholder="`${t('search')}…`"
                class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-3 text-xs text-[var(--text-primary)] outline-none"
                @keydown.enter.prevent="memPage = 1; load()"
              />
            </div>
            <DfButton size="xs" variant="primary" @click="memPage = 1; load()">{{ t('search') }}</DfButton>
            <DfButton v-if="memSearch" size="xs" variant="ghost" @click="memSearch = ''; memPage = 1; load()">{{ t('clearSearch') }}</DfButton>
          </div>

          <div v-if="!memories.length" class="df-glass-panel rounded-2xl py-16 px-6 text-center space-y-2">
            <Brain class="h-8 w-8 mx-auto text-[var(--accent-strong)]" />
            <p class="text-sm font-semibold text-[var(--text-primary)]">{{ t('memoryVault') }}</p>
            <p class="text-xs text-[var(--text-muted)] max-w-md mx-auto leading-relaxed">{{ t('memoryEmptyHint') }}</p>
          </div>
          <div v-else class="space-y-2.5">
            <article v-for="(m, idx) in memories" :key="m.id || idx" class="df-glass-panel rounded-xl p-4 flex flex-col sm:flex-row sm:items-start justify-between gap-3 sm:gap-4">
              <div class="space-y-1.5 min-w-0 flex-1">
                <div class="flex flex-wrap items-center gap-2 text-[11px]">
                  <strong v-if="m.entity || m.title" class="text-xs font-bold text-[var(--text-primary)]">{{ m.entity || m.title }}</strong>
                  <span v-if="m.relation" class="px-2 py-0.5 rounded bg-[var(--accent-soft)] text-[var(--accent-strong)] font-medium">{{ m.relation }}</span>
                  <span
                    v-if="m.confidence !== undefined"
                    class="px-2 py-0.5 rounded font-mono"
                    :class="Number(m.confidence) < 0.5 ? 'bg-[var(--warning-soft)] text-[var(--warning)]' : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
                  >
                    {{ Math.round(Number(m.confidence) * 100) }}%
                  </span>
                  <span v-if="m.round" class="font-mono text-[var(--text-muted)]">R{{ m.round }}</span>
                </div>
                <p class="text-[13.5px] text-[var(--text-secondary)] leading-relaxed">{{ m.value || m.content || m.text || m.summary }}</p>
              </div>
              <div v-if="m.id" class="flex items-center justify-end gap-1.5 pt-2 border-t border-[var(--border-subtle)]/70 sm:pt-0 sm:border-t-0 shrink-0">
                <DfButton size="icon" variant="outline" :title="`${t('edit')} ${String(m.entity || m.title || m.id || '')}`" :aria-label="`${t('edit')} ${String(m.entity || m.title || m.id || '')}`" @click="openEditMemory(m)"><Edit3 class="h-3.5 w-3.5" /></DfButton>
                <DfButton size="icon" variant="danger" :title="`${t('delete')} ${String(m.entity || m.title || m.id || '')}`" :aria-label="`${t('delete')} ${String(m.entity || m.title || m.id || '')}`" @click="deleteMemory(m)"><Trash2 class="h-3.5 w-3.5" /></DfButton>
              </div>
            </article>

            <div v-if="memTotalPages > 1" class="flex items-center justify-between pt-2 pb-16 sm:pb-0 text-xs text-[var(--text-muted)]">
              <span>{{ memTotal }}</span>
              <div class="flex items-center gap-2">
                <DfButton size="xs" :disabled="memPage <= 1" @click="memPage--">←</DfButton>
                <span class="font-mono">{{ memPage }} / {{ memTotalPages }}</span>
                <DfButton size="xs" :disabled="memPage >= memTotalPages" @click="memPage++">→</DfButton>
              </div>
            </div>
          </div>
        </template>

        <DfModal :open="Boolean(editingMem)" :title="t('editMemory')" width="max-w-lg" @close="editingMem = null">
          <div v-if="editingMem" class="space-y-3">
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div class="space-y-1">
                <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('memoryEntity') }}</label>
                <DfInput v-model="editingMem.entity" />
              </div>
              <div class="space-y-1">
                <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('memoryRelation') }}</label>
                <DfInput v-model="editingMem.relation" />
              </div>
            </div>
            <div class="space-y-1">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('memoryValue') }}</label>
              <textarea v-model="editingMem.value" rows="4" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-xs text-[var(--text-primary)] outline-none" />
            </div>
            <div class="space-y-1">
              <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('memoryConfidence') }} ({{ Math.round(editingMem.confidence * 100) }}%)</label>
              <input v-model.number="editingMem.confidence" type="range" min="0" max="1" step="0.05" class="w-full accent-[var(--accent)]" />
            </div>
          </div>
          <template #footer>
            <DfButton variant="ghost" @click="editingMem = null">{{ t('cancel') }}</DfButton>
            <DfButton variant="primary" :loading="saving" @click="saveMemoryEdit">{{ t('saveAction') }}</DfButton>
          </template>
        </DfModal>
      </template>

      <!-- REAL GAME DIALOGUE, PROCESSING & HEALTH LOGS -->
      <template v-else-if="mode === 'logs'">
        <div v-if="!gameKey" class="df-glass-panel rounded-2xl py-16 px-6 text-center space-y-3">
          <FileText class="h-8 w-8 mx-auto text-[var(--accent-strong)]" />
          <p class="text-sm font-semibold text-[var(--text-primary)]">{{ t('chooseSavePrompt') }}</p>
          <DfButton size="sm" variant="primary" @click="router.push('/overview')">{{ t('backToOverview') }}</DfButton>
        </div>
        <template v-else>
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="inline-flex max-w-full overflow-x-auto df-no-scrollbar rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1">
              <button type="button" class="h-8 px-3 shrink-0 whitespace-nowrap rounded-lg text-xs font-semibold cursor-pointer" :class="logTab === 'dialogue' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="logTab = 'dialogue'">{{ t('gameDialogueLogs') }} ({{ logEntries.length }})</button>
              <button type="button" class="h-8 px-3 shrink-0 whitespace-nowrap rounded-lg text-xs font-semibold cursor-pointer" :class="logTab === 'processing' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="logTab = 'processing'">{{ t('gameProcessingLogs') }}</button>
              <button type="button" class="h-8 px-3 shrink-0 whitespace-nowrap rounded-lg text-xs font-semibold cursor-pointer" :class="logTab === 'health' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="logTab = 'health'">{{ t('gameHealthAndWhispers') }} ({{ healthEvents.length + whispers.length }})</button>
            </div>
            <div class="w-32">
              <DfSelect v-model="logPageSize" size="xs">
                <option :value="10">{{ t('logsPerPage', { n: 10 }) }}</option>
                <option :value="20">{{ t('logsPerPage', { n: 20 }) }}</option>
                <option :value="50">{{ t('logsPerPage', { n: 50 }) }}</option>
              </DfSelect>
            </div>
          </div>

          <div v-if="logTab === 'dialogue'" class="space-y-3">
            <p v-if="!logEntries.length" class="df-glass-panel rounded-2xl py-12 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
            <article v-for="(entry, i) in logEntries" :key="entry.round || i" class="df-glass-panel rounded-xl p-4 space-y-2.5">
              <div class="flex items-center justify-between text-xs font-mono text-[var(--accent-strong)]">
                <div class="flex items-center gap-2">
                  <span>{{ t('roundLabel', { round: entry.round ?? i + 1 }) }}</span>
                  <span v-if="entry.gm_response" class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[10.5px] font-sans font-semibold">{{ t('gmWorkbench') }}</span>
                </div>
                <span v-if="entry.swipes?.length" class="text-[var(--text-muted)]">{{ entry.swipes.length }}</span>
              </div>
              <div v-if="(entry as Record<string, unknown>).player_actions && Array.isArray((entry as Record<string, unknown>).player_actions)" class="space-y-1.5 pb-2 border-b border-[var(--border-subtle)]">
                <div
                  v-for="(act, ai) in ((entry as Record<string, unknown>).player_actions as Array<Record<string, unknown>>)"
                  :key="ai"
                  class="rounded-lg bg-[var(--bg-surface-2)]/80 px-3 py-2 text-xs"
                >
                  <strong class="text-[var(--accent-strong)] mr-1.5">{{ act.character_name || act.player || act.user_id || t('player') }}:</strong>
                  <span class="text-[var(--text-primary)]">{{ act.action || act.text || act.content }}</span>
                </div>
              </div>
              <div v-if="entry.gm_response" class="df-prose text-xs" v-html="renderMarkdown(stripNarrativeTags(entry.gm_response))" />
              <div v-if="entry.state_changes?.length" class="flex flex-wrap gap-1.5 pt-2 border-t border-[var(--border-subtle)]">
                <span v-for="(sc, k) in entry.state_changes" :key="k" class="px-2 py-0.5 rounded bg-[var(--bg-surface-2)] text-[11px] text-[var(--text-secondary)]">{{ sc }}</span>
              </div>
            </article>
          </div>

          <div v-else-if="logTab === 'processing'" class="space-y-2 font-mono text-xs">
            <div v-for="(entry, i) in [...logEntries].reverse()" :key="entry.round || i" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 space-y-1.5">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="text-[var(--accent-strong)] font-bold">
                  {{ t('roundLabel', { round: entry.round ?? i + 1 }) }}
                </span>
                <span
                  class="px-2 py-0.5 rounded text-[10.5px] font-semibold"
                  :class="entryTagsSummary(entry).hasTags
                    ? 'bg-[var(--success-soft)] text-[var(--success)]'
                    : 'bg-[var(--warning-soft)] text-[var(--warning)]'"
                >
                  {{ entryTagsSummary(entry).hasTags
                    ? t('logsTagsCount', { count: entryTagsSummary(entry).count })
                    : t('logsNoStateTags') }}
                </span>
              </div>
              <div v-if="entryTagsSummary(entry).tags.length" class="flex flex-wrap gap-1.5">
                <span
                  v-for="(tag, ti) in entryTagsSummary(entry).tags"
                  :key="ti"
                  class="px-2 py-0.5 rounded bg-[var(--bg-surface-2)] text-[11px] text-[var(--text-primary)]"
                >
                  {{ tag }}
                </span>
              </div>
              <div v-if="entry.state_changes?.length" class="flex flex-wrap gap-1.5 pt-1 border-t border-[var(--border-subtle)]">
                <span
                  v-for="(sc, k) in entry.state_changes"
                  :key="k"
                  class="px-2 py-0.5 rounded bg-[var(--accent-soft)] text-[11px] text-[var(--accent-strong)] font-sans"
                >
                  {{ sc }}
                </span>
              </div>
            </div>
            <p v-if="!logEntries.length" class="df-glass-panel rounded-2xl py-12 text-center text-xs text-[var(--text-muted)] font-sans">{{ t('noLogs') }}</p>
          </div>

          <div v-else class="space-y-4">
            <div v-if="healthStatusChips.length" class="df-glass-panel rounded-xl p-4 space-y-2">
              <h3 class="text-xs font-bold text-[var(--accent-strong)]">{{ t('systemRecords') }}</h3>
              <div class="flex flex-wrap gap-1.5">
                <span
                  v-for="chip in healthStatusChips"
                  :key="chip.key"
                  class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[var(--bg-surface-2)] text-xs"
                >
                  <strong class="text-[var(--text-primary)]">{{ chip.key }}</strong>
                  <span class="font-mono text-[var(--text-muted)]">{{ chip.val }}</span>
                </span>
              </div>
            </div>
            <div class="df-glass-panel rounded-xl p-4 space-y-2">
              <h3 class="text-xs font-bold text-[var(--accent-strong)]">{{ t('healthEventsLabel') }} ({{ healthEvents.length }})</h3>
              <p v-if="!healthEvents.length" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
              <div v-for="(ev, i) in healthEvents.slice(0, 15)" :key="String(ev.id || i)" class="rounded-lg bg-[var(--bg-surface-2)] p-2.5 text-xs space-y-0.5">
                <strong class="text-[var(--text-primary)]">{{ ev.title || ev.code }}</strong>
                <p class="text-[var(--text-muted)]">{{ ev.message }}</p>
              </div>
            </div>
            <div class="df-glass-panel rounded-xl p-4 space-y-2">
              <h3 class="text-xs font-bold text-[var(--info)]">{{ t('privateNotesTitle') }} ({{ whispers.length }})</h3>
              <p v-if="!whispers.length" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
              <div v-for="(w, i) in whispers.slice(-10)" :key="i" class="rounded-lg bg-[var(--bg-surface-2)] p-2.5 text-xs">
                <strong class="text-[var(--info)]">{{ w.character_name || w.speaker || 'GM' }}: </strong>
                <span class="text-[var(--text-secondary)]">{{ w.text }}</span>
              </div>
            </div>
          </div>

          <div v-if="logTotalPages > 1" class="flex items-center justify-end gap-2 pb-16 sm:pb-0 text-xs text-[var(--text-muted)]">
            <DfButton size="xs" :disabled="logPage <= 1" @click="logPage--">←</DfButton>
            <span class="font-mono">{{ logPage }} / {{ logTotalPages }}</span>
            <DfButton size="xs" :disabled="logPage >= logTotalPages" @click="logPage++">→</DfButton>
          </div>
        </template>
      </template>

      <!-- Legal Markdown -->
      <template v-else>
        <div class="df-glass-panel rounded-2xl p-6 md:p-8 df-prose" v-html="renderMarkdown(legalContent)" />
      </template>
    </DfLoadingState>
  </DfPageShell>
</template>
