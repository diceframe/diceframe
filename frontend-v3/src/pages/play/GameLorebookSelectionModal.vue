<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { BookOpen, Check, Lock } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { api, apiBlob, errorMessage } from '@/api/client'
import { gamesApi } from '@/api/endpoints'
import { parseAgentConfirmResponse } from './agentConfirmParser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

interface GameBook {
  id: string
  name: string
  enabled: boolean
  entry_count: number
  selected: boolean
  locked?: boolean
}

interface GameLorebookState {
  game_key: string
  world_id: string
  world_name: string
  mode: 'auto' | 'explicit'
  max_books: number
  books: GameBook[]
}

interface PlanApproval {
  session_id: string
  approval_id: string
  plan_digest: string
  label: string
  preview: {
    target_name?: string
    books?: Array<{ id: string; name: string }>
  }
}

const props = defineProps<{
  open: boolean
  gameKey: string
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  changed: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const state = ref<GameLorebookState | null>(null)
const selected = ref<string[]>([])
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const approval = ref<PlanApproval | null>(null)
let epoch = 0

async function load() {
  if (!props.gameKey) return
  const token = ++epoch
  loading.value = true
  busy.value = false
  error.value = ''
  state.value = null
  selected.value = []
  approval.value = null
  try {
    const res = await gamesApi.gameLorebooks(props.gameKey)
    if (token !== epoch || !props.open) return
    if (res.ok === false) throw new Error(res.error || t('requestFailed'))
    state.value = res
    selected.value = (res.books || [])
      .filter(book => book.selected && !book.locked && book.enabled)
      .map(book => book.id)
  } catch (err) {
    if (token === epoch && props.open) error.value = errorMessage(err)
  } finally {
    if (token === epoch) loading.value = false
  }
}

function toggleBook(book: GameBook) {
  if (book.locked || !book.enabled || busy.value) return
  const next = new Set(selected.value)
  if (next.has(book.id)) next.delete(book.id)
  else if (next.size < (state.value?.max_books || 16)) next.add(book.id)
  selected.value = [...next]
}

async function planSelection() {
  if (!state.value || busy.value || selected.value.length > state.value.max_books) return
  const token = ++epoch
  const identity = props.gameKey
  busy.value = true
  error.value = ''
  try {
    const res = await api<{ ok: boolean; session_id: string; approval: Omit<PlanApproval, 'session_id'>; error?: string }>(
      '/assistant/agent/plan',
      {
        method: 'POST',
        body: JSON.stringify({
          tool: 'set_game_lorebooks',
          arguments: { game_key: identity, book_ids: selected.value },
        }),
      },
    )
    if (token !== epoch || !props.open || props.gameKey !== identity) return
    if (!res.ok) throw new Error(res.error || t('requestFailed'))
    approval.value = { ...res.approval, session_id: res.session_id }
  } catch (err) {
    if (token === epoch && props.open) error.value = errorMessage(err)
  } finally {
    if (token === epoch) busy.value = false
  }
}

async function confirmPlan(approved: boolean) {
  if (!approval.value) {
    if (!approved) emit('update:open', false)
    return
  }
  if (busy.value) {
    if (!approved) {
      approval.value = null
      emit('update:open', false)
    }
    return
  }
  const current = approval.value
  busy.value = true
  error.value = ''
  try {
    const response = await apiBlob('/assistant/agent/confirm', {
      method: 'POST',
      body: JSON.stringify({
        session_id: current.session_id,
        approval_id: current.approval_id,
        plan_digest: current.plan_digest,
        approved,
      }),
    })
    const rawText = await response.text()
    const res = parseAgentConfirmResponse(rawText, t('requestFailed'))
    if (res.ok === false || res.result?.ok === false) {
      throw new Error(res.result?.error || res.error || t('requestFailed'))
    }
    if (approved) {
      toast.success(t('saved'))
      emit('changed')
    }
    approval.value = null
    emit('update:open', false)
  } catch (err) {
    if (approved) {
      error.value = errorMessage(err)
    }
  } finally {
    busy.value = false
    if (!approved) {
      approval.value = null
      emit('update:open', false)
    }
  }
}

function handleClose() {
  if (approval.value) {
    void confirmPlan(false)
    return
  }
  emit('update:open', false)
}

watch(
  () => [props.open, props.gameKey] as const,
  ([isOpen]) => {
    if (isOpen && props.gameKey) void load()
    else epoch += 1
  },
  { immediate: true },
)

onBeforeUnmount(() => { epoch += 1 })
</script>

<template>
  <DfModal :open="open" :title="t('lorebookSelectTitle')" width="max-w-lg" @close="handleClose">
    <div class="space-y-3 text-xs">
      <p v-if="loading" class="py-6 text-center text-[var(--text-muted)]">{{ t('loading') }}…</p>

      <div v-else-if="approval" class="space-y-3">
        <p class="font-semibold text-[var(--accent-strong)]">{{ state?.world_name }}</p>
        <p v-if="error" class="text-[var(--danger)]">{{ error }}</p>
        <div v-if="approval.preview.books?.length" class="flex flex-wrap gap-1.5">
          <span
            v-for="b in approval.preview.books"
            :key="b.id"
            class="px-2.5 py-1 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-medium"
          >
            {{ b.name }}
          </span>
        </div>
        <p v-else class="text-[var(--text-muted)]">{{ t('none') }}</p>
      </div>

      <div v-else-if="error" class="space-y-2">
        <p class="text-[var(--danger)]">{{ error }}</p>
        <DfButton size="xs" variant="outline" @click="load">{{ t('refresh') }}</DfButton>
      </div>

      <template v-else-if="state">
        <div class="flex items-center justify-between text-[var(--text-muted)]">
          <span class="inline-flex items-center gap-1.5 font-medium text-[var(--text-secondary)]">
            <BookOpen class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ state.world_name }}</span>
          </span>
          <span class="font-mono">{{ selected.length }} / {{ state.max_books }}</span>
        </div>
        <div class="space-y-1.5 max-h-72 overflow-y-auto pr-1">
          <label
            v-for="book in state.books"
            :key="book.id"
            class="flex items-center justify-between gap-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3 py-2.5 cursor-pointer"
            :class="{ 'opacity-60 cursor-not-allowed': !book.enabled || book.locked }"
          >
            <span class="flex items-center gap-2 min-w-0">
              <input
                type="checkbox"
                class="accent-[var(--accent)]"
                :checked="selected.includes(book.id) || Boolean(book.locked && book.selected)"
                :disabled="!book.enabled || book.locked || busy"
                @change="toggleBook(book)"
              >
              <span class="truncate text-[var(--text-primary)] font-medium">{{ book.name }}</span>
            </span>
            <span class="inline-flex items-center gap-1 text-[11px] font-mono text-[var(--text-muted)] shrink-0">
              <Lock v-if="book.locked" class="h-3 w-3" />
              <span>{{ book.entry_count }}</span>
            </span>
          </label>
        </div>
      </template>
    </div>

    <template #footer>
      <template v-if="approval">
        <DfButton variant="ghost" :disabled="busy" @click="confirmPlan(false)">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="busy" @click="confirmPlan(true)">
          <Check class="h-3.5 w-3.5" />
          <span>{{ t('confirm') }}</span>
        </DfButton>
      </template>
      <template v-else>
        <DfButton variant="ghost" :disabled="busy" @click="handleClose">{{ t('cancel') }}</DfButton>
        <DfButton
          v-if="state"
          variant="primary"
          :loading="busy"
          :disabled="selected.length > state.max_books"
          @click="planSelection"
        >
          {{ t('saveAction') }}
        </DfButton>
      </template>
    </template>
  </DfModal>
</template>
