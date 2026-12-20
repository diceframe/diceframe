<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Eye, EyeOff, FlaskConical, Globe } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { errorMessage } from '@/api/client'
import {
  lorebookApi,
  type LorePerspectivePreviewResponse,
} from '@/api/modules/lorebook'
import type { LoreEntry, PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { formatTraceTag } from './lorebookHelpers'

const props = defineProps<{
  open: boolean
  worldId: string
  bookId: string
  gameKey: string
  entries: LoreEntry[]
  characters: PlayerSeat[]
}>()

const emit = defineEmits<{ close: [] }>()

const { t } = useAppLocale()

const viewer = ref('gm')
const filter = ref<'all' | 'visible' | 'hidden'>('all')
const perspectiveLoading = ref(false)
const perspectiveError = ref('')
const perspective = ref<LorePerspectivePreviewResponse | null>(null)

const sampleText = ref('')
const activationLoading = ref(false)
const activationError = ref('')
const matchedEntries = ref<Array<Record<string, unknown>>>([])
const traceRows = ref<Array<Record<string, unknown>>>([])

const entryNameById = computed(() => {
  const map = new Map<string, string>()
  for (const e of props.entries) {
    if (e.id) map.set(e.id, e.name)
  }
  return map
})

const characterViewerLocked = computed(() => !props.gameKey || !props.characters.length)

const projectedEntries = computed(() => {
  const proj = perspective.value?.projections || {}
  return props.entries
    .filter(e => Boolean(e.id))
    .map(e => ({
      id: String(e.id),
      name: e.name,
      visible: proj[String(e.id)]?.visible ?? true,
      audience: proj[String(e.id)]?.audience || String((e as Record<string, unknown>).visibility || 'public'),
    }))
    .filter((item) => {
      if (filter.value === 'visible') return item.visible
      if (filter.value === 'hidden') return !item.visible
      return true
    })
})

const readableTraces = computed(() =>
  traceRows.value
    .filter(row => viewer.value === 'gm' || Boolean(row.entry_id || row.id))
    .map(row => formatTraceTag(row, t, entryNameById.value)),
)

async function loadPerspective() {
  if (!props.worldId) {
    perspective.value = null
    return
  }
  perspectiveLoading.value = true
  perspectiveError.value = ''
  try {
    const isChar = viewer.value !== 'gm' && viewer.value !== 'party'
    perspective.value = await lorebookApi.worldPerspectivePreview(props.worldId, {
      viewer: viewer.value,
      ...(isChar && props.gameKey ? { game_key: props.gameKey } : {}),
    })
  } catch (err) {
    perspective.value = null
    perspectiveError.value = errorMessage(err)
  } finally {
    perspectiveLoading.value = false
  }
}

async function runActivationPreview() {
  if (!sampleText.value.trim()) return
  activationError.value = ''
  if (!props.gameKey) {
    activationError.value = t('loreActivationNeedsGame')
    return
  }
  activationLoading.value = true
  try {
    const selectedChar = props.characters.find(c => c.user_id === viewer.value)
    const viewerPayload = viewer.value === 'gm'
      ? { is_gm: true }
      : { is_gm: false, uid: viewer.value === 'party' ? '' : viewer.value, name: selectedChar?.character_name || '' }
    const res = await lorebookApi.activationPreview({
      book_id: props.bookId || undefined,
      game_key: props.gameKey,
      action_text: sampleText.value.trim(),
      viewer: viewerPayload,
    })
    if (res.ok === false) throw new Error(res.error || t('activationPreview'))
    matchedEntries.value = res.matched || res.entries || []
    traceRows.value = res.trace || []
  } catch (err) {
    matchedEntries.value = []
    traceRows.value = []
    activationError.value = errorMessage(err)
  } finally {
    activationLoading.value = false
  }
}

watch(
  () => [props.open, props.worldId, viewer.value] as const,
  ([isOpen]) => {
    if (isOpen) void loadPerspective()
  },
  { immediate: true },
)
</script>

<template>
  <DfModal :open="open" :title="t('lorePerspectiveTitle')" width="max-w-2xl" @close="emit('close')">
    <div class="space-y-4 text-xs">
      <!-- Perspective Selector (Works with or without an active save!) -->
      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3.5 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
            <Globe class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('loreViewerLabel') }}</span>
          </div>
          <div class="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              class="h-7 px-2.5 rounded-lg border cursor-pointer"
              :class="viewer === 'gm' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]'"
              @click="viewer = 'gm'"
            >{{ t('perspectiveGm') }}</button>
            <button
              type="button"
              class="h-7 px-2.5 rounded-lg border cursor-pointer"
              :class="viewer === 'party' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]'"
              @click="viewer = 'party'"
            >{{ t('perspectiveParty') }}</button>
            <button
              v-for="ch in characters"
              :key="ch.user_id"
              type="button"
              :disabled="characterViewerLocked"
              class="h-7 px-2.5 rounded-lg border cursor-pointer disabled:opacity-45"
              :class="viewer === ch.user_id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]'"
              @click="viewer = ch.user_id"
            >{{ ch.character_name || ch.user_id }}</button>
          </div>
        </div>

        <p v-if="perspectiveLoading" class="text-[var(--text-muted)]">{{ t('loading') }}</p>
        <p v-else-if="perspectiveError" class="text-[var(--danger)]">{{ perspectiveError }}</p>
        <div v-else-if="perspective?.summary" class="grid grid-cols-2 sm:grid-cols-4 gap-2">
          <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-2">
            <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('loreSummaryVisible') }}</span>
            <strong class="text-sm text-[var(--accent-strong)] tabular-nums">{{ perspective.summary.visible }} / {{ perspective.summary.total }}</strong>
          </div>
          <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-2">
            <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('visibilityPublic') }}</span>
            <strong class="text-sm text-[var(--text-primary)] tabular-nums">{{ perspective.summary.public }}</strong>
          </div>
          <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-2">
            <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('visibilityCharacters') }}</span>
            <strong class="text-sm text-[var(--text-primary)] tabular-nums">{{ perspective.summary.character_only }}</strong>
          </div>
          <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-2">
            <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('visibilityGm') }}</span>
            <strong class="text-sm text-[var(--warning)] tabular-nums">{{ perspective.summary.gm_secret }}</strong>
          </div>
        </div>

        <!-- Per-entry Projection Filter & List -->
        <div v-if="perspective?.projections" class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
          <div class="flex items-center gap-1.5">
            <button
              v-for="mode in (['all', 'visible', 'hidden'] as const)"
              :key="mode"
              type="button"
              class="h-6 px-2 rounded-md text-[11px] cursor-pointer"
              :class="filter === mode ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
              @click="filter = mode"
            >{{ mode === 'all' ? t('all') : mode === 'visible' ? t('loreSummaryVisible') : t('loreFilterHidden') }}</button>
          </div>
          <div class="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto">
            <span
              v-for="item in projectedEntries"
              :key="item.id"
              class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11px]"
              :class="item.visible
                ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/50 text-[var(--text-primary)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)] line-through'"
            >
              <Eye v-if="item.visible" class="h-3 w-3 text-[var(--accent-strong)]" />
              <EyeOff v-else class="h-3 w-3" />
              <span>{{ item.name }}</span>
            </span>
          </div>
        </div>
      </section>

      <!-- Activation Preview with Readable Trace Tags -->
      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 p-3.5 space-y-2.5">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
            <FlaskConical class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('activationPreview') }}</span>
          </div>
          <span v-if="!gameKey" class="text-[11px] text-[var(--text-muted)]">{{ t('loreActivationNeedsGame') }}</span>
        </div>

        <textarea
          v-model="sampleText"
          rows="3"
          :placeholder="t('activationPreviewPlaceholder')"
          class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 text-xs outline-none focus:border-[var(--accent-border)]"
        />

        <div class="flex justify-end">
          <DfButton
            size="xs"
            variant="primary"
            :loading="activationLoading"
            :disabled="!sampleText.trim() || !gameKey"
            @click="runActivationPreview"
          >
            <FlaskConical class="h-3.5 w-3.5" />
            <span>{{ t('activationPreview') }}</span>
          </DfButton>
        </div>

        <p v-if="activationError" class="rounded-lg bg-[var(--danger-soft)] px-2.5 py-1.5 text-[var(--danger)]">{{ activationError }}</p>

        <div v-if="matchedEntries.length" class="space-y-1.5 max-h-36 overflow-y-auto">
          <div
            v-for="(m, i) in matchedEntries"
            :key="i"
            class="rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)]/50 px-3 py-2"
          >
            <strong class="text-[var(--accent-strong)]">{{ m.name || m.title || m.id }}</strong>
            <span v-if="m.reason" class="block text-[11px] text-[var(--text-secondary)] mt-0.5">{{ m.reason }}</span>
          </div>
        </div>

        <div v-if="readableTraces.length" class="space-y-1.5 max-h-40 overflow-y-auto pt-1">
          <div
            v-for="(tag, idx) in readableTraces"
            :key="`${tag.entryId}-${idx}`"
            class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-1.5"
            :title="tag.rawTitle"
          >
            <span class="font-medium text-[var(--text-primary)] truncate">{{ tag.entryLabel }}</span>
            <div class="flex items-center gap-1.5 shrink-0">
              <span
                class="px-1.5 py-0.5 rounded text-[10.5px] font-semibold"
                :class="tag.included ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
              >
                {{ tag.stateLabel }}
              </span>
              <span class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[10.5px] text-[var(--text-secondary)]">
                {{ tag.reasonLabel }}
              </span>
            </div>
          </div>
        </div>
      </section>
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('close') }}</DfButton>
    </template>
  </DfModal>
</template>
