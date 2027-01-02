<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Heart, MessageCircle, Send, Sparkles, Volume2 } from 'lucide-vue-next'
import type { PhoneContact, PhoneDmMessage } from '@/api/modules/socialPhone'
import PhoneAvatar from './PhoneAvatar.vue'
import DfBadge, { type DfBadgeVariant } from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { useAppLocale } from '@/lib/i18n'

const selectedNpcKey = defineModel<string>('selectedNpcKey', { default: '' })

const props = withDefaults(defineProps<{
  gameKey: string
  contacts: PhoneContact[]
  threads: Record<string, PhoneDmMessage[]>
  sending?: boolean
}>(), {
  sending: false,
})

const emit = defineEmits<{
  send: [payload: { npcKey: string; text: string }]
  speak: [payload: { text: string; speakerName: string; npcKey: string; emotion?: string }]
  'open-stage': [npcKey: string]
}>()

const { t } = useAppLocale()
const draft = ref('')
const messagesEl = ref<HTMLElement | null>(null)

const activeContact = computed<PhoneContact | null>(() => {
  if (!props.contacts.length) return null
  return props.contacts.find(c => c.npc_key === selectedNpcKey.value) || props.contacts[0] || null
})

const activeMessages = computed<PhoneDmMessage[]>(() => {
  const contact = activeContact.value
  if (!contact) return []
  return props.threads[contact.npc_key] || []
})

function affectionVariant(score: number): DfBadgeVariant {
  if (score >= 60) return 'accent'
  if (score >= 20) return 'success'
  if (score < 0) return 'danger'
  return 'neutral'
}

function affectionTierLabel(score: number): string {
  if (score >= 80) return t('socialPhone.tierDevoted', { score })
  if (score >= 50) return t('socialPhone.tierClose', { score })
  if (score >= 20) return t('socialPhone.tierFriendly', { score })
  if (score < 0) return t('socialPhone.tierWary', { score })
  return t('socialPhone.tierNeutral', { score })
}

function emotionLabel(emotion: string): string {
  const key = `socialPhone.emotion_${emotion}`
  const localized = String(t(key))
  return localized !== key ? localized : emotion
}

function scrollToBottom() {
  void nextTick(() => {
    const el = messagesEl.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

watch(
  () => [activeContact.value?.npc_key, activeMessages.value.length],
  () => scrollToBottom(),
)

function selectContact(npcKey: string) {
  selectedNpcKey.value = npcKey
}

function onSubmit() {
  const contact = activeContact.value
  const text = draft.value.trim()
  if (!contact || !text || props.sending) return
  draft.value = ''
  emit('send', { npcKey: contact.npc_key, text })
}

function onSpeak(msg: PhoneDmMessage) {
  const contact = activeContact.value
  if (!contact) return
  emit('speak', {
    text: msg.text,
    speakerName: contact.name,
    npcKey: contact.npc_key,
    emotion: msg.emotion,
  })
}
</script>

<template>
  <DfEmptyState
    v-if="!contacts.length"
    :icon="MessageCircle"
    :title="t('socialPhone.dmEmptyContactsTitle')"
    :description="t('socialPhone.dmEmptyContactsDesc')"
  />

  <div v-else class="grid grid-cols-1 md:grid-cols-[208px_minmax(0,1fr)] gap-3 min-h-[400px]">
    <!-- Contacts sidebar / mobile strip -->
    <aside class="flex md:flex-col gap-1.5 overflow-x-auto md:overflow-y-auto md:max-h-[58dvh] pb-1 md:pb-0 md:pr-1 df-no-scrollbar">
      <DfButton
        v-for="contact in contacts"
        :key="contact.npc_key"
        variant="ghost"
        size="sm"
        :aria-pressed="activeContact?.npc_key === contact.npc_key"
        :data-testid="`phone-contact-${contact.npc_key}`"
        class="h-auto w-auto min-w-[172px] md:min-w-0 md:w-full justify-start whitespace-normal text-left p-2.5 rounded-2xl border transition-all"
        :class="activeContact?.npc_key === contact.npc_key
          ? 'bg-[var(--accent-soft)]/75 border-[var(--accent-border)] text-[var(--text-primary)] shadow-sm'
          : 'bg-[var(--bg-surface-1)]/70 border-[var(--border-subtle)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)]/80'"
        @click="selectContact(contact.npc_key)"
      >
        <div class="flex items-center gap-2.5 w-full min-w-0">
          <PhoneAvatar
            :standing-portrait="contact.standing_portrait"
            :portrait="contact.portrait"
            :game-key="gameKey"
            :name="contact.name"
            :size="38"
          />
          <div class="min-w-0 flex-1 space-y-0.5">
            <div class="flex items-center justify-between gap-1.5">
              <span class="truncate text-[13px] font-semibold text-[var(--text-primary)]">
                {{ contact.name }}
              </span>
              <DfBadge :variant="affectionVariant(contact.affection)" size="sm" class="shrink-0">
                <Heart class="h-2.5 w-2.5" aria-hidden="true" />
                <span>{{ contact.affection }}</span>
              </DfBadge>
            </div>
            <p class="truncate text-[11.5px] text-[var(--text-muted)] font-normal">
              {{ contact.last_message?.text || t('socialPhone.noMessagesYet') }}
            </p>
          </div>
        </div>
      </DfButton>
    </aside>

    <!-- Active DM conversation -->
    <section
      v-if="activeContact"
      class="flex flex-col min-h-[380px] max-h-[58dvh] rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/85 overflow-hidden"
    >
      <header class="flex items-center justify-between gap-2.5 px-3.5 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55">
        <div class="flex items-center gap-2.5 min-w-0">
          <PhoneAvatar
            :standing-portrait="activeContact.standing_portrait"
            :portrait="activeContact.portrait"
            :game-key="gameKey"
            :name="activeContact.name"
            :size="34"
          />
          <div class="min-w-0">
            <div class="flex items-center gap-2 min-w-0">
              <span class="truncate text-[14px] font-semibold text-[var(--text-primary)]">
                {{ activeContact.name }}
              </span>
              <DfBadge :variant="affectionVariant(activeContact.affection)" size="sm" class="shrink-0">
                {{ affectionTierLabel(activeContact.affection) }}
              </DfBadge>
            </div>
          </div>
        </div>

        <DfButton
          size="xs"
          variant="outline"
          class="shrink-0"
          data-testid="phone-open-stage-btn"
          @click="emit('open-stage', activeContact.npc_key)"
        >
          <Sparkles class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ t('socialPhone.openStageBtn') }}</span>
        </DfButton>
      </header>

      <div
        ref="messagesEl"
        class="flex-1 overflow-y-auto px-3.5 py-3 space-y-3 bg-[var(--bg-canvas)]/30"
        :class="!activeMessages.length ? 'flex items-center justify-center' : ''"
      >
        <DfEmptyState
          v-if="!activeMessages.length"
          :icon="MessageCircle"
          :title="t('socialPhone.dmEmptyThreadTitle')"
          :description="t('socialPhone.dmEmptyThreadDesc')"
          class="border-none bg-transparent py-6 max-w-xs"
        />

        <div
          v-for="msg in activeMessages"
          :key="msg.id"
          class="flex items-end gap-2"
          :class="msg.sender === 'player' ? 'justify-end' : 'justify-start'"
        >
          <PhoneAvatar
            v-if="msg.sender === 'npc'"
            :standing-portrait="activeContact.standing_portrait"
            :portrait="activeContact.portrait"
            :game-key="gameKey"
            :name="activeContact.name"
            :size="28"
            class="mb-1"
          />

          <div
            class="max-w-[80%] space-y-1"
            :class="msg.sender === 'player' ? 'items-end flex flex-col' : 'items-start flex flex-col'"
          >
            <div
              class="rounded-2xl px-3.5 py-2 text-[14px] leading-relaxed whitespace-pre-wrap break-words border"
              :class="msg.sender === 'player'
                ? 'bg-[var(--accent-soft)] border-[var(--accent-border)] text-[var(--text-primary)] rounded-br-md'
                : 'bg-[var(--bg-surface-2)] border-[var(--border-subtle)] text-[var(--text-primary)] rounded-bl-md'"
            >
              {{ msg.text }}
            </div>

            <div class="flex items-center gap-1.5 px-1 text-[11.5px] text-[var(--text-muted)]">
              <span v-if="msg.in_game_time">{{ msg.in_game_time }}</span>
              <DfBadge
                v-if="msg.sender === 'npc' && msg.emotion && msg.emotion !== 'neutral'"
                variant="neutral"
                size="sm"
              >
                {{ emotionLabel(msg.emotion) }}
              </DfBadge>
              <DfButton
                v-if="msg.sender === 'npc'"
                size="icon"
                variant="ghost"
                class="h-6 w-6 rounded-md"
                :aria-label="t('socialPhone.speakMessage')"
                :data-testid="`phone-speak-${msg.id}`"
                @click="onSpeak(msg)"
              >
                <Volume2 class="h-3.5 w-3.5" aria-hidden="true" />
              </DfButton>
            </div>
          </div>
        </div>
      </div>

      <form
        class="flex items-center gap-2 px-3 py-2.5 border-t border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50"
        @submit.prevent="onSubmit"
      >
        <DfInput
          v-model="draft"
          :disabled="sending"
          :placeholder="t('socialPhone.dmInputPlaceholder')"
          :aria-label="t('socialPhone.dmInputPlaceholder')"
          data-testid="phone-dm-input"
          class="flex-1 min-w-0"
        />
        <DfButton
          type="submit"
          size="md"
          variant="primary"
          class="shrink-0"
          :loading="sending"
          :disabled="!draft.trim() || sending"
          data-testid="phone-dm-send"
          :aria-label="t('socialPhone.sendDmBtn')"
        >
          <Send class="h-4 w-4" aria-hidden="true" />
          <span>{{ t('socialPhone.sendDmBtn') }}</span>
        </DfButton>
      </form>
    </section>
  </div>
</template>
