<script setup lang="ts">
import { ref, watch } from 'vue'
import { MessageSquare, Send } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { PlayerSeat, PrivateMessage } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  gameKey: string
  players: PlayerSeat[]
  privateMessages: PrivateMessage[]
  gmTitle: string
  isGm: boolean
  readonly?: boolean
  refreshVersion?: number
}>()

const emit = defineEmits<{ refresh: [] }>()

const { t } = useAppLocale()
const toast = useToastStore()

const talkMessages = ref<Array<{ id?: string; speaker?: string; text?: string }>>([])
const talkDraft = ref('')
const privateDraft = ref('')
const privateRecipient = ref('')
const busy = ref(false)
const activeSub = ref<'talk' | 'private'>('talk')

async function loadTalk() {
  if (!props.gameKey) return
  try {
    const [sp, tt] = await Promise.allSettled([
      gamesApi.tableSpeech(props.gameKey),
      gamesApi.tableTalk(props.gameKey),
    ])
    const speechLines = sp.status === 'fulfilled'
      ? (sp.value.lines || sp.value.entries || []).map(x => ({
        id: x.id,
        speaker: (x as Record<string, unknown>).speaker_name as string || x.speaker,
        text: x.text,
      }))
      : []
    const talkLines = tt.status === 'fulfilled' ? (tt.value.exchanges || tt.value.messages || []) : []
    talkMessages.value = speechLines.length ? speechLines : talkLines
  } catch { /* ignore */ }
}

async function sendTalk() {
  if (!talkDraft.value.trim() || busy.value || props.readonly) return
  busy.value = true
  try {
    await gamesApi.say(props.gameKey, talkDraft.value.trim())
    talkDraft.value = ''
    await loadTalk()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function sendPrivate() {
  if (!privateDraft.value.trim() || busy.value || props.readonly) return
  const target = privateRecipient.value || props.players[0]?.user_id || ''
  busy.value = true
  try {
    await gamesApi.privateMessage(props.gameKey, { text: privateDraft.value.trim(), user_id: target || undefined })
    privateDraft.value = ''
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

watch(() => [props.gameKey, props.refreshVersion], () => { void loadTalk() }, { immediate: true })
watch(() => props.players, (list) => {
  if (!privateRecipient.value && list.length) privateRecipient.value = list[0]!.user_id
}, { immediate: true })
</script>

<template>
  <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-2.5 text-xs">
    <div class="flex items-center justify-between gap-2">
      <span class="inline-flex items-center gap-1.5 font-semibold text-[var(--accent-strong)]">
        <MessageSquare class="h-3.5 w-3.5" />
        <span>{{ t('tabTableTalk') }}</span>
      </span>
      <div class="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-0.5 text-[10.5px]">
        <button
          type="button"
          class="px-2 py-0.5 rounded-md cursor-pointer"
          :class="activeSub === 'talk' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
          @click="activeSub = 'talk'; loadTalk()"
        >
          {{ t('tabTableTalk') }}
        </button>
        <button
          type="button"
          class="px-2 py-0.5 rounded-md cursor-pointer"
          :class="activeSub === 'private' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
          @click="activeSub = 'private'"
        >
          {{ t('privateNotesTitle') }}
        </button>
      </div>
    </div>

    <template v-if="activeSub === 'talk'">
      <div class="max-h-36 overflow-y-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-1.5">
        <p v-if="!talkMessages.length" class="text-[11px] text-[var(--text-muted)]">{{ t('none') }}</p>
        <div v-for="(m, i) in talkMessages.slice(-20)" :key="m.id || i" class="text-[11.5px] leading-snug">
          <strong class="text-[var(--accent-strong)]">{{ m.speaker || t('player') }}: </strong>
          <span class="text-[var(--text-primary)]">{{ m.text }}</span>
        </div>
      </div>
      <div v-if="!readonly" class="flex gap-1.5">
        <DfInput v-model="talkDraft" :placeholder="t('sendTalkPlaceholder')" @keydown.enter.prevent="sendTalk" />
        <DfButton size="sm" variant="primary" :loading="busy" :disabled="!talkDraft.trim()" @click="sendTalk">
          <Send class="h-3.5 w-3.5" />
        </DfButton>
      </div>
    </template>

    <template v-else>
      <div v-if="isGm && players.length" class="flex items-center justify-between gap-2">
        <span class="text-[11px] text-[var(--text-muted)]">{{ t('party') }}</span>
        <select
          v-model="privateRecipient"
          class="h-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-[11px] text-[var(--text-primary)] outline-none"
        >
          <option v-for="p in players" :key="p.user_id" :value="p.user_id">{{ p.character_name }}</option>
        </select>
      </div>
      <div class="max-h-36 overflow-y-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-1.5">
        <p v-if="!privateMessages.length" class="text-[11px] text-[var(--text-muted)]">{{ t('none') }}</p>
        <div v-for="(m, i) in privateMessages.slice(-15)" :key="m.id || i" class="text-[11.5px] leading-snug">
          <strong class="text-[var(--info)]">{{ m.character_name || m.speaker || gmTitle }}: </strong>
          <span class="text-[var(--text-primary)]">{{ m.text }}</span>
        </div>
      </div>
      <div v-if="!readonly" class="flex gap-1.5">
        <DfInput v-model="privateDraft" :placeholder="t('privateNotesTitle')" @keydown.enter.prevent="sendPrivate" />
        <DfButton size="sm" variant="outline" :loading="busy" :disabled="!privateDraft.trim()" @click="sendPrivate">
          <Send class="h-3.5 w-3.5" />
        </DfButton>
      </div>
    </template>
  </section>
</template>
