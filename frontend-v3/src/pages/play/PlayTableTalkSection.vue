<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { MessageSquare, Send } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { gamesApi } from '@/api/endpoints'
import type { PlayViewerQuery } from '@/api/modules/games'
import { errorMessage } from '@/api/client'
import type { PlayerSeat, PrivateMessage } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { playerColorStyle } from '@/utils/playerColor'

interface TalkFeedItem {
  id: string
  actorUid?: string
  speaker: string
  text: string
  reply?: string
  mode?: string
  at: string
}

const props = defineProps<{
  gameKey: string
  players: PlayerSeat[]
  privateMessages: PrivateMessage[]
  gmTitle: string
  isGm: boolean
  activeUserId?: string
  viewerQuery?: PlayViewerQuery
  readonly?: boolean
  refreshVersion?: number
}>()

const emit = defineEmits<{ refresh: [] }>()

const { t } = useAppLocale()
const toast = useToastStore()

const talkMessages = ref<TalkFeedItem[]>([])
const talkFeedEl = ref<HTMLElement | null>(null)
const talkDraft = ref('')
const talkMode = ref<'out_of_character' | 'in_character'>('out_of_character')
const privateDraft = ref('')
const privateRecipient = ref('')
const busy = ref(false)
const activeSub = ref<'talk' | 'private'>('talk')

function scrollFeedToBottom() {
  void nextTick(() => {
    if (talkFeedEl.value) talkFeedEl.value.scrollTop = talkFeedEl.value.scrollHeight
  })
}

async function loadTalk() {
  if (!props.gameKey) return
  try {
    const [sp, tt] = await Promise.allSettled([
      gamesApi.tableSpeech(props.gameKey, props.viewerQuery),
      gamesApi.tableTalk(props.gameKey, props.viewerQuery),
    ])
    const items: TalkFeedItem[] = []
    if (sp.status === 'fulfilled') {
      for (const u of sp.value.utterances || []) {
        if (!u.text) continue
        items.push({
          id: u.id || `sp-${items.length}`,
          actorUid: u.actor_uid || '',
          speaker: u.actor_name || u.actor_uid || t('player'),
          text: u.text,
          mode: u.mode,
          at: u.created_at || '',
        })
      }
    }
    if (tt.status === 'fulfilled') {
      for (const ex of tt.value.exchanges || []) {
        if (!ex.question && !ex.answer) continue
        items.push({
          id: ex.id || `tt-${items.length}`,
          actorUid: ex.actor_uid || '',
          speaker: ex.actor_name || ex.actor_uid || t('player'),
          text: ex.question || '',
          reply: ex.answer || '',
          mode: 'gm_qa',
          at: ex.created_at || '',
        })
      }
    }
    items.sort((a, b) => (a.at || '').localeCompare(b.at || ''))
    talkMessages.value = items
    scrollFeedToBottom()
  } catch { /* ignore */ }
}

async function sendTalk() {
  const text = talkDraft.value.trim()
  if (!text || busy.value || props.readonly) return
  busy.value = true
  try {
    const res = await gamesApi.say(
      props.gameKey,
      text,
      { mode: talkMode.value, audience: 'table', userId: props.activeUserId || undefined },
      props.viewerQuery,
    )
    talkDraft.value = ''
    if (res?.utterance?.text) {
      const u = res.utterance
      if (!talkMessages.value.some(m => m.id === u.id)) {
        talkMessages.value = [
          ...talkMessages.value,
          {
            id: u.id || `sp-${Date.now()}`,
            actorUid: u.actor_uid || props.activeUserId || '',
            speaker: u.actor_name || u.actor_uid || t('player'),
            text: u.text || text,
            mode: u.mode,
            at: u.created_at || new Date().toISOString(),
          },
        ]
        scrollFeedToBottom()
      }
    } else {
      await loadTalk()
    }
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

function privateMessageHeader(m: PrivateMessage): { sender: string; recipient: string } {
  const source = String(m.source || '').trim().toLowerCase()
  const targetName = String(m.recipient || m.character_name || m.user_id || '').trim()
  if (source === 'gm') {
    return { sender: props.gmTitle, recipient: targetName }
  }
  const sender = String(m.speaker || (source === 'system' ? props.gmTitle : m.character_name || props.gmTitle)).trim()
  const recipient = sender !== targetName ? targetName : ''
  return { sender, recipient }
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
      <div ref="talkFeedEl" class="max-h-44 overflow-y-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-2">
        <p v-if="!talkMessages.length" class="text-[11px] text-[var(--text-muted)]">{{ t('none') }}</p>
        <div
          v-for="m in talkMessages.slice(-30)"
          :key="m.id"
          :style="playerColorStyle(m.actorUid || m.speaker, players)"
          class="text-[11.5px] leading-snug space-y-0.5"
        >
          <div>
            <span
              v-if="m.mode === 'in_character'"
              class="mr-1 px-1 py-0.5 rounded bg-[var(--accent-soft)] text-[9.5px] font-semibold text-[var(--accent-strong)]"
            >IC</span>
            <strong class="df-player-speaker-text">{{ m.speaker }}: </strong>
            <span class="text-[var(--text-primary)] whitespace-pre-wrap break-words">{{ m.text }}</span>
          </div>
          <div v-if="m.reply" class="pl-2 border-l-2 border-[var(--info)]/45 text-[11px] text-[var(--text-secondary)] whitespace-pre-wrap break-words">
            <strong class="text-[var(--info)]">{{ gmTitle }}: </strong>{{ m.reply }}
          </div>
        </div>
      </div>
      <div v-if="!readonly" class="space-y-1.5">
        <div class="flex items-center gap-1.5">
          <button
            type="button"
            class="h-6 px-2 rounded-md border text-[10.5px] cursor-pointer transition-colors"
            :class="talkMode === 'out_of_character'
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)]'"
            @click="talkMode = 'out_of_character'"
          >
            OOC
          </button>
          <button
            type="button"
            class="h-6 px-2 rounded-md border text-[10.5px] cursor-pointer transition-colors"
            :class="talkMode === 'in_character'
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)]'"
            @click="talkMode = 'in_character'"
          >
            IC
          </button>
        </div>
        <div class="flex gap-1.5">
          <DfInput v-model="talkDraft" class="text-[16px] sm:text-xs" :placeholder="t('sendTalkPlaceholder')" @keydown.enter.prevent="sendTalk" />
          <DfButton size="sm" variant="primary" :loading="busy" :disabled="!talkDraft.trim()" :title="t('send')" :aria-label="t('send')" @click="sendTalk">
            <Send class="h-3.5 w-3.5" />
          </DfButton>
        </div>
      </div>
    </template>

    <template v-else>
      <div v-if="isGm && players.length" class="flex items-center justify-between gap-2">
        <span class="text-[11px] text-[var(--text-muted)]">{{ t('party') }}</span>
        <select
          v-model="privateRecipient"
          class="h-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-[16px] sm:text-[11px] text-[var(--text-primary)] outline-none"
        >
          <option v-for="p in players" :key="p.user_id" :value="p.user_id">{{ p.character_name }}</option>
        </select>
      </div>
      <div class="max-h-36 overflow-y-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-1.5">
        <p v-if="!privateMessages.length" class="text-[11px] text-[var(--text-muted)]">{{ t('none') }}</p>
        <div v-for="(m, i) in privateMessages.slice(-15)" :key="m.id || i" class="text-[11.5px] leading-snug">
          <strong class="text-[var(--info)]">
            {{ privateMessageHeader(m).sender }}<template v-if="privateMessageHeader(m).recipient"> → {{ privateMessageHeader(m).recipient }}</template>:
          </strong>
          <span class="text-[var(--text-primary)]">{{ m.text }}</span>
        </div>
      </div>
      <div v-if="isGm && !readonly" class="flex gap-1.5">
        <DfInput v-model="privateDraft" class="text-[16px] sm:text-xs" :placeholder="t('privateNotesTitle')" @keydown.enter.prevent="sendPrivate" />
        <DfButton size="sm" variant="outline" :loading="busy" :disabled="!privateDraft.trim()" :title="t('send')" :aria-label="t('send')" @click="sendPrivate">
          <Send class="h-3.5 w-3.5" />
        </DfButton>
      </div>
    </template>
  </section>
</template>
