<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ArrowLeft, Bot, RefreshCw, RotateCcw, Settings2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { gamesApi } from '@/api/endpoints'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import {
  aiSeatReasonKey,
  hasRoleplayVoice,
  parseAISeatResponse,
  speechModeChoices,
  type AISeatResponse,
  type AISeatSettings,
  type AISeatSpeechMode,
  type AISeatStyle,
} from './aiSeats'

const props = defineProps<{
  open: boolean
  gameKey: string
  players: PlayerSeat[]
}>()

const emit = defineEmits<{
  close: []
  changed: []
}>()

const { t } = useAppLocale()

const state = ref<AISeatResponse | null>(null)
const loading = ref(false)
const error = ref('')
const busy = ref(false)
const editorOpen = ref(false)
const editedUid = ref<string | undefined>(undefined)

const provider = ref('')
const model = ref('')
const style = ref<AISeatStyle | ''>('')
const speechMode = ref<AISeatSpeechMode | ''>('')
const customNote = ref('')
const loadedSpeechMode = ref<AISeatSpeechMode | ''>('')
const loadedNote = ref('')
const editRevision = ref(0)

let epoch = 0
let pollTimer: number | undefined

const providers = computed(() => state.value?.providers || [])
const providerRef = computed(() => provider.value || state.value?.defaults.provider_ref || state.value?.application?.provider_ref || '')
const models = computed(() => providers.value.find(p => p.id === providerRef.value)?.models || [])
const speechModes = computed(() => speechModeChoices(state.value))
const inheritLabel = computed(() => (editedUid.value === undefined ? t('aiSeat_inheritApp') : t('aiSeat_inheritGame')))
const editorName = computed(() => (
  editedUid.value === undefined ? t('aiSeat_defaults') : playerName(editedUid.value)
))
const seatRows = computed(() => props.players.map(player => ({
  player,
  seat: state.value?.seats[player.user_id] || null,
})))

const providerOptions = computed(() => {
  const options: Array<{ value: string; label: string; disabled?: boolean }> = [
    { value: '', label: inheritLabel.value },
    ...providers.value.map(p => ({ value: p.id, label: p.name })),
  ]
  if (provider.value && !providers.value.some(p => p.id === provider.value)) {
    options.push({ value: provider.value, label: `${provider.value} · ${t('aiSeat_unavailable')}`, disabled: true })
  }
  return options
})

const modelOptions = computed(() => {
  const options: Array<{ value: string; label: string; disabled?: boolean }> = [
    { value: '', label: inheritLabel.value },
    ...models.value.map(item => ({ value: item, label: item })),
  ]
  if (model.value && !models.value.includes(model.value)) {
    options.push({ value: model.value, label: `${model.value} · ${t('aiSeat_unavailable')}`, disabled: true })
  }
  return options
})

const styleOptions = computed(() => [
  { value: '', label: inheritLabel.value },
  ...(state.value?.styles || []).map(item => ({ value: item, label: t(`aiSeat_${item}`) })),
])

const speechModeOptions = computed(() => [
  { value: '', label: inheritLabel.value },
  ...speechModes.value.map(item => ({ value: item, label: t(`aiSeat_${item}`) })),
])

function playerName(uid?: string): string {
  if (!uid) return ''
  return props.players.find(p => p.user_id === uid)?.character_name || uid
}

function reasonLabel(code: unknown): string {
  return t(aiSeatReasonKey(String(code || '')))
}

function stopPolling() {
  if (pollTimer !== undefined) {
    window.clearInterval(pollTimer)
    pollTimer = undefined
  }
}

function startPolling() {
  stopPolling()
  pollTimer = window.setInterval(() => {
    if (!props.open || busy.value) return
    void refresh()
  }, 4000)
}

function outcomeFingerprint(value: AISeatResponse | null): string {
  if (!value) return ''
  return JSON.stringify(Object.entries(value.seats).map(([uid, seat]) => [uid, seat.last_outcome]))
}

async function refresh() {
  if (!props.open || !props.gameKey) return
  const current = epoch
  if (!state.value) loading.value = true
  try {
    const result = parseAISeatResponse(await gamesApi.aiSeats(props.gameKey))
    if (current !== epoch || !props.open) return
    const previous = outcomeFingerprint(state.value)
    state.value = result
    if (!editorOpen.value) error.value = ''
    if (previous && outcomeFingerprint(result) !== previous) emit('changed')
  } catch {
    if (current === epoch && props.open) error.value = t('aiSeat_error')
  } finally {
    if (current === epoch) loading.value = false
  }
}

function openEditor(uid?: string) {
  if (!state.value) return
  editedUid.value = uid
  const settings = uid === undefined ? state.value.defaults : state.value.seats[uid]?.settings || {}
  provider.value = settings.provider_ref || ''
  model.value = settings.model || ''
  style.value = settings.style || ''
  speechMode.value = settings.speech_mode || ''
  customNote.value = settings.custom_note || ''
  loadedSpeechMode.value = speechMode.value
  loadedNote.value = customNote.value.trim()
  editRevision.value = state.value.revision
  error.value = ''
  editorOpen.value = true
}

function onProviderChange(value: string | number) {
  provider.value = String(value)
  model.value = ''
}

async function reloadEditor() {
  const uid = editedUid.value
  await refresh()
  if (state.value) openEditor(uid)
}

async function save() {
  if (!state.value || busy.value) return
  busy.value = true
  error.value = ''
  const note = customNote.value.trim()
  const settings: AISeatSettings = {
    provider_ref: provider.value || null,
    model: model.value.trim() || null,
    style: style.value || null,
  }
  if (speechMode.value !== loadedSpeechMode.value) settings.speech_mode = speechMode.value || null
  if (note !== loadedNote.value) settings.custom_note = note || null
  const payload = { settings, expected_revision: editRevision.value }
  try {
    const result = editedUid.value === undefined
      ? await gamesApi.updateAiSeatDefaults(props.gameKey, payload)
      : await gamesApi.updateAiSeat(props.gameKey, editedUid.value, payload)
    state.value = parseAISeatResponse(result)
    editorOpen.value = false
    emit('changed')
  } catch {
    error.value = t('aiSeat_error')
  } finally {
    busy.value = false
  }
}

async function retrySeat(uid: string) {
  if (!props.gameKey || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const result = await gamesApi.retryAiSeat(props.gameKey, uid)
    if (result.ok !== true || !result.ai_seats) throw new Error('retry failed')
    state.value = parseAISeatResponse(result.ai_seats)
    emit('changed')
  } catch {
    error.value = t('aiSeat_error')
  } finally {
    busy.value = false
  }
}

async function stopHosting(uid: string) {
  if (!props.gameKey || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await gamesApi.setPlayerControl(props.gameKey, uid, 'human')
    await refresh()
    emit('changed')
  } catch {
    error.value = t('aiSeat_error')
  } finally {
    busy.value = false
  }
}

watch(
  () => props.open,
  (open) => {
    epoch += 1
    stopPolling()
    state.value = null
    editorOpen.value = false
    loading.value = false
    busy.value = false
    error.value = ''
    if (open) {
      void refresh()
      startPolling()
    }
  },
  { immediate: true },
)

watch(
  () => props.gameKey,
  () => {
    if (!props.open) return
    epoch += 1
    state.value = null
    editorOpen.value = false
    error.value = ''
    void refresh()
  },
)

onBeforeUnmount(() => {
  epoch += 1
  stopPolling()
})
</script>

<template>
  <DfModal :open="open" :title="t('aiSeat_title')" width="max-w-2xl" @close="emit('close')">
    <div class="space-y-4 text-xs">
      <template v-if="!editorOpen">
        <div class="flex flex-wrap items-start justify-between gap-2">
          <p class="flex-1 min-w-[220px] text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
            {{ t('aiSeat_combat') }}
          </p>
          <div class="flex items-center gap-1.5 shrink-0">
            <DfButton size="xs" variant="ghost" :loading="loading" :disabled="!state || busy" :title="t('refresh')" :aria-label="t('refresh')" @click="refresh">
              <RefreshCw class="h-3.5 w-3.5" />
            </DfButton>
            <DfButton size="sm" variant="outline" :disabled="!state || busy" @click="openEditor()">
              <Settings2 class="h-3.5 w-3.5" />
              <span>{{ t('aiSeat_defaults') }}</span>
            </DfButton>
          </div>
        </div>

        <p v-if="loading && !state" role="status" class="py-6 text-center text-[var(--text-muted)]">{{ t('aiSeat_loading') }}</p>
        <p v-if="error" role="alert" class="rounded-xl border border-[var(--danger)]/40 bg-[var(--danger-soft)]/40 px-3 py-2 text-[var(--danger)]">{{ error }}</p>

        <div v-if="state" class="space-y-2">
          <article
            v-for="row in seatRows"
            :key="row.player.user_id"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-1.5"
            :data-testid="`ai-seat-${row.player.user_id}`"
          >
            <div class="flex flex-wrap items-center justify-between gap-2">
              <strong class="inline-flex items-center gap-1.5 text-[var(--text-primary)]">
                <Bot class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
                <span>{{ row.player.character_name || row.player.user_id }}</span>
              </strong>
              <DfButton size="xs" variant="outline" :disabled="busy" @click="openEditor(row.player.user_id)">
                {{ t('aiSeat_configure') }}
              </DfButton>
            </div>

            <template v-if="row.seat">
              <p class="text-[11.5px] text-[var(--text-secondary)]">
                {{ row.seat.provider_name || '—' }} · {{ row.seat.model || '—' }} ·
                {{ t(`aiSeat_${row.seat.style || 'character'}`) }} ·
                {{ t(`aiSeat_${row.seat.speech_mode || 'action_and_dialogue'}`) }}
              </p>
              <p class="text-[11px] text-[var(--text-muted)]">
                {{ hasRoleplayVoice(row.seat.roleplay_profile) ? t('aiSeat_roleplayLinked') : t('aiSeat_roleplayUnset') }}
              </p>
              <p v-if="row.seat.custom_note" class="rounded-lg border-l-2 border-[var(--accent-strong)] bg-[var(--accent-soft)]/30 px-2.5 py-1.5 text-[11px] text-[var(--text-primary)]">
                {{ row.seat.custom_note }}
              </p>
              <small class="block text-[10.5px] text-[var(--text-muted)]">{{ row.seat.inherits ? t('aiSeat_inherited') : t('aiSeat_override') }}</small>

              <p v-if="!row.seat.ready" class="text-[11.5px] text-[var(--danger)]" role="status">{{ reasonLabel(row.seat.reason) }}</p>

              <template v-if="row.player.control?.mode === 'ai'">
                <p v-if="row.seat.generating" role="status" class="text-[11.5px] text-[var(--accent-strong)]">{{ t('aiSeat_generating') }}</p>
                <p v-else-if="row.seat.last_outcome" role="status" class="text-[11.5px] text-[var(--text-secondary)]">
                  {{ t('aiSeat_round') }} {{ row.seat.last_outcome.round }}:
                  {{ row.seat.last_outcome.status === 'fallback' ? t('aiSeat_fallback') : row.seat.last_outcome.status === 'added' ? t('aiSeat_added') : t('aiSeat_skipped') }}
                  <span v-if="row.seat.last_outcome.reason"> · {{ reasonLabel(row.seat.last_outcome.reason) }}</span>
                </p>
                <p v-if="row.seat.retry_reason" class="text-[11px] text-[var(--text-muted)]">{{ reasonLabel(row.seat.retry_reason) }}</p>
                <div class="flex flex-wrap items-center gap-1.5 pt-0.5">
                  <DfButton
                    size="xs"
                    variant="outline"
                    :loading="busy"
                    :disabled="busy || row.seat.generating || !row.seat.ready || Boolean(row.seat.retry_reason)"
                    @click="retrySeat(row.player.user_id)"
                  >
                    <RotateCcw class="h-3.5 w-3.5" />
                    <span>{{ t('aiSeat_retry') }}</span>
                  </DfButton>
                  <DfButton size="xs" variant="ghost" :disabled="busy" @click="stopHosting(row.player.user_id)">
                    {{ t('aiSeat_stop') }}
                  </DfButton>
                </div>
              </template>
            </template>
            <p v-else class="text-[11px] text-[var(--text-muted)]">{{ t('aiSeat_loading') }}</p>
          </article>
        </div>
      </template>

      <template v-else>
        <div class="flex items-center gap-2 pb-2 border-b border-[var(--border-subtle)]">
          <DfButton size="xs" variant="ghost" :disabled="busy" :title="t('back')" :aria-label="t('back')" @click="editorOpen = false">
            <ArrowLeft class="h-3.5 w-3.5" />
          </DfButton>
          <strong class="text-[var(--text-primary)]">{{ t('aiSeat_title') }} · {{ editorName }}</strong>
        </div>

        <form class="space-y-3" @submit.prevent="save">
          <label class="block space-y-1">
            <span class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('aiSeat_provider') }}</span>
            <DfSelect
              :model-value="provider"
              :options="providerOptions"
              :aria-label="t('aiSeat_provider')"
              @update:model-value="onProviderChange"
            />
          </label>

          <label class="block space-y-1">
            <span class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('aiSeat_model') }}</span>
            <DfSelect
              v-if="models.length"
              v-model="model"
              :options="modelOptions"
              :aria-label="t('aiSeat_model')"
            />
            <DfInput
              v-else
              v-model="model"
              maxlength="160"
              :placeholder="inheritLabel"
              :aria-label="t('aiSeat_model')"
            />
          </label>

          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label class="block space-y-1">
              <span class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('aiSeat_style') }}</span>
              <DfSelect v-model="style" :options="styleOptions" :aria-label="t('aiSeat_style')" />
            </label>
            <label class="block space-y-1">
              <span class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('aiSeat_speechMode') }}</span>
              <DfSelect v-model="speechMode" :options="speechModeOptions" :aria-label="t('aiSeat_speechMode')" />
            </label>
          </div>

          <label class="block space-y-1">
            <span class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('aiSeat_customNote') }}</span>
            <textarea
              v-model="customNote"
              rows="2"
              maxlength="200"
              :placeholder="t('aiSeat_customNotePlaceholder')"
              class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/90 px-3 py-2 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--accent-border)] focus:ring-2 focus:ring-[var(--accent-soft)]"
            />
            <span class="block text-[10.5px] text-[var(--text-muted)]">{{ t('aiSeat_customNoteHint') }}</span>
          </label>

          <p class="text-[11px] text-[var(--text-muted)]">{{ t('aiSeat_unchanged') }}</p>
          <p v-if="error" role="alert" class="rounded-xl border border-[var(--danger)]/40 bg-[var(--danger-soft)]/40 px-3 py-2 text-[var(--danger)]">{{ error }}</p>

          <div class="flex flex-wrap items-center justify-end gap-1.5 pt-1">
            <DfButton type="button" size="sm" variant="ghost" :disabled="busy" @click="editorOpen = false">
              {{ t('aiSeat_cancel') }}
            </DfButton>
            <DfButton type="button" size="sm" variant="outline" :disabled="busy" @click="reloadEditor">
              {{ t('aiSeat_reload') }}
            </DfButton>
            <DfButton type="submit" size="sm" variant="primary" :loading="busy" :disabled="busy">
              {{ t('aiSeat_save') }}
            </DfButton>
          </div>
        </form>
      </template>
    </div>
  </DfModal>
</template>
