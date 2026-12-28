<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { useAppLocale } from '@/lib/i18n'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type {
  RulesetCommLink,
  RulesetCommMessage,
  RulesetCommSendingMessage,
  RulesetCommunications,
} from './commContract'

const SENDING_REF = 'spell:sending'
const BOND_REF = 'spell:telepathic_bond'
const OTHER_TARGET = '__other__'
const MAX_WORDS = 25

const props = withDefaults(defineProps<{
  communications?: RulesetCommunications | null
  playerActor: string
  sendingSlots?: number[]
  bondSlots?: number[]
  isGm?: boolean
  busy?: boolean
}>(), {
  communications: null,
  sendingSlots: () => [],
  bondSlots: () => [],
  isGm: false,
  busy: false,
})

const emit = defineEmits<{
  submit: [payload: JsonRecord, onAccepted?: () => void]
}>()

const { t } = useAppLocale()
const EMPTY: RulesetCommunications = { messages: [], links: [], party: [], is_gm: false }

const data = computed<RulesetCommunications>(() => props.communications || EMPTY)
const party = computed(() => data.value.party || [])
const links = computed<RulesetCommLink[]>(() => data.value.links || [])
const planes = computed<string[]>(() => data.value.planes || [])
const sendingMessages = computed<RulesetCommSendingMessage[]>(() => (
  (data.value.messages || []).filter(
    (item): item is RulesetCommSendingMessage => item.channel === 'sending',
  )
))
const bondMessages = computed(() => (
  (data.value.messages || []).filter(item => item.channel === 'bond')
))

// ---- sending compose ----
const targetActor = ref('')
const otherTarget = ref('')
const sendingText = ref('')
const replyDraft = reactive<Record<string, string>>({})
const replyPlane = reactive<Record<string, boolean>>({})

const wordCount = computed(() => (
  sendingText.value.trim() ? sendingText.value.trim().split(/\s+/).length : 0
))
const sendingLabel = computed(() => {
  if (targetActor.value === OTHER_TARGET) return otherTarget.value.trim()
  const chosen = party.value.find(item => item.actor_id === targetActor.value)
  return String(chosen?.name || '').trim()
})
const hasSending = computed(() => props.sendingSlots.length > 0)
const hasBond = computed(() => props.bondSlots.length > 0)
const sendingSlot = computed(() => hasSending.value ? Math.min(...props.sendingSlots) : null)
const canSendSending = computed(() => sendingSlot.value !== null && Boolean(
  sendingLabel.value && sendingText.value.trim() && !props.busy,
))

function sendSending(): void {
  if (!canSendSending.value) return
  emit('submit', {
    type: 'cast_spell',
    actor_id: props.playerActor,
    spell_ref: SENDING_REF,
    slot_level: sendingSlot.value,
    declarations: [{
      kind: 'creature', label: sendingLabel.value,
      ...(targetActor.value === OTHER_TARGET ? {} : { anchor: targetActor.value }),
    }],
    message: sendingText.value.trim(),
  }, () => { sendingText.value = '' })
}

function submitReply(item: RulesetCommSendingMessage): void {
  const text = (replyDraft[item.id] || '').trim()
  const mayJudge = props.isGm && item.can_judge
  if (props.busy || (!mayJudge && (!item.can_reply || !text))) return
  const payload: JsonRecord = {
    type: 'comm.reply',
    actor_id: props.playerActor,
    message_id: item.id,
    text,
  }
  if (mayJudge) payload.cross_plane = Boolean(replyPlane[item.id])
  emit('submit', payload, () => { replyDraft[item.id] = '' })
}

function submitBlock(item: RulesetCommSendingMessage): void {
  emit('submit', {
    type: 'comm.block',
    actor_id: props.playerActor,
    message_id: item.id,
  })
}

function statusLabel(status: string): string {
  if (status === 'delivered') return t('fieldCommsStatusDelivered')
  if (status === 'awaiting_gm') return t('fieldCommsStatusAwaitingGm')
  if (status === 'blocked') return t('fieldCommsStatusBlocked')
  if (status === 'failed_cross_plane') return t('fieldCommsStatusFailedPlane')
  return status
}

// ---- telepathic bond ----
const bondPicks = reactive<Record<string, boolean>>({})
const bondOthers = ref('')
const bondRitual = ref(false)
const linkDraft = reactive<Record<string, string>>({})

const bondDeclarations = computed(() => {
  const declarations: JsonRecord[] = party.value
    .filter(item => bondPicks[item.actor_id] && item.name)
    .map(item => ({ kind: 'creature', label: item.name, anchor: item.actor_id }))
  for (const raw of bondOthers.value.split(/[,，\n]/)) {
    const label = raw.trim()
    if (label) declarations.push({ kind: 'creature', label })
  }
  return declarations
})
const paidBondSlot = computed(() => props.bondSlots.filter(level => level > 0).sort((a, b) => a - b)[0])
const canRitualBond = computed(() => props.bondSlots.includes(0))
const ritualBond = computed(() => canRitualBond.value && (bondRitual.value || paidBondSlot.value === undefined))
const canCastBond = computed(() => Boolean(
  bondDeclarations.value.length && !props.busy && (ritualBond.value || paidBondSlot.value !== undefined),
))

function castBond(): void {
  if (!canCastBond.value) return
  const payload: JsonRecord = {
    type: 'cast_spell',
    actor_id: props.playerActor,
    spell_ref: BOND_REF,
    slot_level: ritualBond.value ? 0 : paidBondSlot.value,
    declarations: bondDeclarations.value,
  }
  if (ritualBond.value) payload.ritual = true
  emit('submit', payload, () => { bondOthers.value = '' })
}

function sendLink(item: RulesetCommLink): void {
  const text = (linkDraft[item.id] || '').trim()
  if (!text || props.busy) return
  emit('submit', {
    type: 'comm.message',
    actor_id: props.playerActor,
    link_id: item.id,
    text,
  }, () => { linkDraft[item.id] = '' })
}

function closeLink(item: RulesetCommLink): void {
  emit('submit', { type: 'comm.link.close', link_id: item.id, reason: 'gm' })
}

function memberNames(item: RulesetCommLink): string {
  const names = item.members.map(
    member => String((item.member_names || {})[member] || member),
  )
  return [...names, ...(item.others || [])].join(' · ')
}

function bondMessageText(item: RulesetCommMessage): string {
  return `${item.sender_name || item.sender}: ${item.text}`
}

// ---- GM plane marks ----
const planeLabel = ref('')

function planeMarked(target: string): boolean {
  return planes.value.includes(target)
}
const planeLabelKey = computed(() => `label:${planeLabel.value.trim().toLowerCase()}`)
const canToggleLabel = computed(() => Boolean(planeLabel.value.trim() && !props.busy))

function toggleActorPlane(actorId: string): void {
  emit('submit', {
    type: 'comm.plane.set', actor_id: props.playerActor,
    target: actorId, cross_plane: !planeMarked(actorId),
  })
}

function toggleLabelPlane(): void {
  if (!canToggleLabel.value) return
  emit('submit', {
    type: 'comm.plane.set', actor_id: props.playerActor,
    target: planeLabel.value.trim(), cross_plane: !planeMarked(planeLabelKey.value),
  })
  planeLabel.value = ''
}
</script>

<template>
  <section class="space-y-2" data-testid="field-comms">
    <h4 class="text-xs font-bold text-[var(--text-primary)]">{{ t('fieldCommsTitle') }}</h4>

    <!-- sending compose -->
    <div
      v-if="hasSending"
      class="space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-3"
      data-testid="comms-sending-form"
    >
      <p class="text-[11px] font-semibold text-[var(--text-secondary)]">{{ t('fieldCommsSendingTitle') }}</p>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <DfField :label="t('fieldCommsSendingTarget')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="targetActor" size="xs" class="rounded-lg">
              <option value="">—</option>
              <option v-for="member in party" :key="member.actor_id" :value="member.actor_id">
                {{ member.name }}
              </option>
              <option :value="OTHER_TARGET">{{ t('fieldCommsOtherTarget') }}</option>
            </DfSelect>
          </template>
        </DfField>
        <DfField v-if="targetActor === OTHER_TARGET" :label="t('fieldCommsOtherTargetLabel')" class="space-y-1">
          <template #default="{ id }">
            <DfInput :id="id" v-model="otherTarget" class="h-8 text-xs" :placeholder="t('fieldCommsOtherTargetPlaceholder')" />
          </template>
        </DfField>
      </div>
      <DfField :label="t('fieldCommsSendingMessage')" class="space-y-1">
        <template #default="{ id }">
          <DfTextarea :id="id" v-model="sendingText" :rows="2" :placeholder="t('fieldCommsSendingPlaceholder')" />
        </template>
      </DfField>
      <div class="flex items-center justify-between gap-2">
        <span class="text-[11px] text-[var(--text-muted)]">{{ t('fieldCommsWordCount', { count: wordCount, max: MAX_WORDS }) }}</span>
        <DfButton size="xs" variant="primary" :disabled="!canSendSending" :loading="busy" data-testid="comms-sending-send" @click="sendSending">
          {{ t('fieldCommsSend') }}
        </DfButton>
      </div>
    </div>

    <!-- sending records -->
    <div v-if="sendingMessages.length" class="space-y-2" data-testid="comms-messages">
      <p class="text-[11px] font-semibold text-[var(--text-secondary)]">{{ t('fieldCommsMessagesTitle') }}</p>
      <article
        v-for="item in sendingMessages"
        :key="item.id"
        class="space-y-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/60 p-3"
        data-testid="comms-message"
        :data-message-id="item.id"
      >
        <header class="flex flex-wrap items-center gap-1.5 text-xs">
          <span class="font-semibold text-[var(--text-primary)]">{{ item.sender_name || item.sender }}</span>
          <span class="text-[var(--text-muted)]">→</span>
          <span class="text-[var(--text-secondary)]">{{ item.target_name || item.target_label }}</span>
          <span class="rounded bg-[var(--bg-surface-2)] px-1.5 py-0.5 text-[11px] text-[var(--text-muted)]">
            {{ statusLabel(item.status) }}
          </span>
          <span v-if="item.answered && !item.reply" class="text-[11px] text-[var(--text-muted)]">
            {{ t('fieldCommsAnswered') }}
          </span>
        </header>
        <p class="whitespace-pre-line text-xs text-[var(--text-primary)]">{{ item.text }}</p>
        <p v-if="item.reply" class="text-[11px] text-[var(--text-secondary)]" data-testid="comms-reply-text">
          <span class="font-semibold">{{ item.reply.from_name || item.reply.from }}:</span>
          {{ item.reply.text }}
        </p>
        <div v-if="item.can_reply || (isGm && item.can_judge)" class="space-y-1.5">
          <DfTextarea
            v-model="replyDraft[item.id]"
            :rows="2"
            :placeholder="t('fieldCommsReplyPlaceholder')"
            :data-testid="`comms-reply-input-${item.id}`"
          />
          <label v-if="isGm && item.can_judge" class="inline-flex items-center gap-1.5 text-[11px] text-[var(--text-secondary)] cursor-pointer">
            <DfSwitch v-model="replyPlane[item.id]" :label="t('fieldCommsCrossPlane')" />
            <span>{{ t('fieldCommsCrossPlane') }}</span>
          </label>
          <DfButton
            size="xs"
            variant="primary"
            :disabled="busy || (!(isGm && item.can_judge) && !(replyDraft[item.id] || '').trim())"
            :data-testid="`comms-reply-submit-${item.id}`"
            @click="submitReply(item)"
          >
            {{ item.can_judge ? t('fieldCommsGmJudge') : t('fieldCommsReply') }}
          </DfButton>
        </div>
        <DfButton
          v-if="item.can_block"
          size="xs"
          variant="ghost"
          :disabled="busy"
          :data-testid="`comms-block-${item.id}`"
          @click="submitBlock(item)"
        >
          {{ t('fieldCommsBlock') }}
        </DfButton>
      </article>
    </div>

    <!-- telepathic bond -->
    <div
      v-if="hasBond"
      class="space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-3"
      data-testid="comms-bond-form"
    >
      <p class="text-[11px] font-semibold text-[var(--text-secondary)]">{{ t('fieldCommsBondTitle') }}</p>
      <p class="text-[11px] text-[var(--text-muted)]">{{ t('fieldCommsBondHint') }}</p>
      <div class="flex flex-wrap gap-2">
        <label
          v-for="member in party"
          :key="member.actor_id"
          class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)] cursor-pointer"
        >
          <DfSwitch v-model="bondPicks[member.actor_id]" :label="member.name" />
          <span>{{ member.name }}</span>
        </label>
      </div>
      <DfField :label="t('fieldCommsBondOthers')" class="space-y-1">
        <template #default="{ id }">
          <DfInput :id="id" v-model="bondOthers" class="h-8 text-xs" :placeholder="t('fieldCommsBondOthersPlaceholder')" />
        </template>
      </DfField>
      <label class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)] cursor-pointer">
        <DfSwitch v-model="bondRitual" :label="t('fieldCommsBondRitual')" />
        <span>{{ t('fieldCommsBondRitual') }}</span>
      </label>
      <DfButton size="xs" variant="primary" :disabled="!canCastBond" :loading="busy" data-testid="comms-bond-cast" @click="castBond">
        {{ t('fieldCommsBondCast') }}
      </DfButton>
    </div>

    <div v-if="links.length" class="space-y-2" data-testid="comms-links">
      <p class="text-[11px] font-semibold text-[var(--text-secondary)]">{{ t('fieldCommsBondLinksTitle') }}</p>
      <article
        v-for="item in links"
        :key="item.id"
        class="space-y-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/60 p-3"
        data-testid="comms-link"
        :data-link-id="item.id"
      >
        <header class="flex flex-wrap items-center gap-1.5 text-xs">
          <span class="font-semibold text-[var(--text-primary)]">{{ memberNames(item) }}</span>
          <span
            class="rounded px-1.5 py-0.5 text-[11px]"
            :class="item.active
              ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]'
              : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
          >
            {{ item.active ? t('fieldCommsBondActive') : t('fieldCommsBondEnded') }}
          </span>
        </header>
        <p class="text-[11px] text-[var(--text-muted)]">
          {{ t('fieldCommsBondExpires', { minute: item.expires_at_minute }) }}
        </p>
        <div v-if="item.can_send" class="flex items-center gap-1.5">
          <DfInput
            v-model="linkDraft[item.id]"
            class="h-8 flex-1 text-xs"
            :placeholder="t('fieldCommsBondMessagePlaceholder')"
            :data-testid="`comms-link-input-${item.id}`"
          />
          <DfButton
            size="xs"
            variant="primary"
            :disabled="busy || !(linkDraft[item.id] || '').trim()"
            :data-testid="`comms-link-send-${item.id}`"
            @click="sendLink(item)"
          >
            {{ t('fieldCommsBondSend') }}
          </DfButton>
        </div>
        <DfButton
          v-if="isGm && item.active"
          size="xs"
          variant="ghost"
          :disabled="busy"
          :data-testid="`comms-link-close-${item.id}`"
          @click="closeLink(item)"
        >
          {{ t('fieldCommsBondClose') }}
        </DfButton>
      </article>
    </div>

    <div v-if="bondMessages.length" class="space-y-1" data-testid="comms-bond-messages">
      <p class="text-[11px] font-semibold text-[var(--text-secondary)]">{{ t('fieldCommsBondMessagesTitle') }}</p>
      <ul class="space-y-1">
        <li v-for="item in bondMessages" :key="item.id" class="text-[11px] text-[var(--text-primary)]">
          {{ bondMessageText(item) }}
        </li>
      </ul>
    </div>

    <!-- GM plane marks -->
    <div
      v-if="isGm"
      class="space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 p-3"
      data-testid="comms-gm-planes"
    >
      <p class="text-[11px] font-semibold text-[var(--text-secondary)]">{{ t('fieldCommsPlaneTitle') }}</p>
      <div class="flex flex-wrap gap-1.5">
        <DfButton
          v-for="member in party"
          :key="member.actor_id"
          size="xs"
          :variant="planeMarked(member.actor_id) ? 'primary' : 'ghost'"
          :disabled="busy"
          :data-testid="`comms-plane-${member.actor_id}`"
          @click="toggleActorPlane(member.actor_id)"
        >
          {{ member.name }} · {{ planeMarked(member.actor_id) ? t('fieldCommsPlaneMarked') : t('fieldCommsPlaneMark') }}
        </DfButton>
      </div>
      <div class="flex items-center gap-1.5">
        <DfInput v-model="planeLabel" class="h-8 flex-1 text-xs" :placeholder="t('fieldCommsPlaneTargetPlaceholder')" />
        <DfButton size="xs" :disabled="!canToggleLabel" data-testid="comms-plane-label-toggle" @click="toggleLabelPlane">
          {{ planeMarked(planeLabelKey) ? t('fieldCommsPlaneClear') : t('fieldCommsPlaneMark') }}
        </DfButton>
      </div>
    </div>

    <p
      v-if="!sendingMessages.length && !links.length && !hasSending && !hasBond && !isGm"
      class="text-[11px] text-[var(--text-muted)]"
      data-testid="comms-empty"
    >
      {{ t('fieldCommsEmpty') }}
    </p>
  </section>
</template>
