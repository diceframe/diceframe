<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { Check, ExternalLink, Shield } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { classifyJoinInvitation, joinInvitationErrorKeys } from '@/features/peer/joinInvitation'
import { useAppLocale } from '@/lib/i18n'
import { STUN_PRESETS, decodePeerInvite, type StunPresetId } from '@/peer/inviteCode'

export type GuestStunChoice = 'invite' | StunPresetId

const props = defineProps<{
  entryVisible: boolean
  sessionActive: boolean
  joining: boolean
  inviteInput: string
  guestStunChoice: GuestStunChoice
  guestCustomStun: string
  privacyConsent: boolean
}>()

const emit = defineEmits<{
  'update:inviteInput': [val: string]
  'update:guestStunChoice': [val: GuestStunChoice]
  'update:guestCustomStun': [val: string]
  'update:privacyConsent': [val: boolean]
  join: []
}>()

const { t } = useAppLocale()

const joinInvitation = computed(() => classifyJoinInvitation(props.inviteInput))
const decodedGuestInvite = computed(() => {
  if (joinInvitation.value.kind !== 'peer') return null
  try { return decodePeerInvite(joinInvitation.value.code) } catch { return null }
})
</script>

<template>
  <section class="df-glass-panel rounded-2xl p-6 space-y-5">
    <div class="space-y-1.5">
      <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('friendJoinLabel') }}</label>
      <textarea
        :value="inviteInput"
        rows="4"
        :placeholder="t('friendJoinPlaceholder')"
        autocomplete="off"
        autocapitalize="off"
        spellcheck="false"
        class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 font-mono text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)] break-all"
        @input="emit('update:inviteInput', ($event.target as HTMLTextAreaElement).value)"
      />
    </div>

    <div v-if="joinInvitation.kind === 'link'" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 p-4 space-y-2 text-xs">
      <strong class="block text-[var(--accent-strong)]">{{ t('friendJoinLinkReady') }}</strong>
      <span class="block font-mono text-[var(--text-secondary)] break-all">{{ joinInvitation.origin }}</span>
      <a :href="joinInvitation.url" target="_blank" rel="noopener noreferrer" class="inline-flex items-center gap-1.5 text-[var(--accent-strong)] font-semibold underline">
        <ExternalLink class="h-3.5 w-3.5" /><span>{{ t('friendJoinOpenLink') }}</span>
      </a>
    </div>

    <template v-else>
      <p v-if="joinInvitation.kind === 'invalid'" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]" role="alert">
        {{ t(joinInvitationErrorKeys[joinInvitation.reason]) }}
      </p>
      <div v-if="decodedGuestInvite" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 p-3.5 text-xs space-y-1">
        <div class="inline-flex items-center gap-1.5 font-semibold text-[var(--accent-strong)]"><Check class="h-3.5 w-3.5" />{{ t('peerInviteValid') }}</div>
        <p v-if="decodedGuestInvite.actorName" class="text-[var(--text-primary)]">{{ t('peerInviteAssignedTo') }} <strong>{{ decodedGuestInvite.actorName }}</strong></p>
        <p class="text-[var(--text-secondary)]">{{ t('peerRoomLabel') }}: <strong class="font-mono">{{ decodedGuestInvite.roomCode }}</strong> · {{ t('peerGameLabel') }}: <strong class="font-mono">{{ decodedGuestInvite.gameKey }}</strong></p>
      </div>

      <div class="space-y-1.5">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('peerGuestStunChoice') }}</label>
        <DfSelect :model-value="guestStunChoice" size="sm" :disabled="sessionActive" @update:model-value="emit('update:guestStunChoice', $event as GuestStunChoice)">
          <option value="invite">{{ t('peerStunUseInvite') }}</option>
          <option v-for="p in STUN_PRESETS" :key="p.id" :value="p.id">{{ t(`peerStunPreset_${p.id}`) }}</option>
        </DfSelect>
        <DfInput v-if="guestStunChoice === 'custom'" :model-value="guestCustomStun" :placeholder="t('peerStunCustomPlaceholder')" :disabled="sessionActive" @update:model-value="emit('update:guestCustomStun', String($event))" />
      </div>

      <label class="flex items-start gap-2.5 text-xs text-[var(--text-secondary)] cursor-pointer select-none">
        <input :checked="privacyConsent" type="checkbox" class="mt-0.5 accent-[var(--accent)]" @change="emit('update:privacyConsent', ($event.target as HTMLInputElement).checked)" />
        <span>
          {{ t('peerDirectConsent') }}
          <RouterLink to="/legal/privacy" class="ml-1 text-[var(--accent-strong)] underline">{{ t('legalPrivacyTitle') }}</RouterLink>
        </span>
      </label>

      <div class="flex justify-end gap-2">
        <DfButton
          size="md"
          variant="primary"
          :loading="joining"
          :disabled="!entryVisible || joinInvitation.kind !== 'peer' || !privacyConsent || sessionActive"
          @click="emit('join')"
        >
          <Shield class="h-4 w-4" /><span>{{ t('peerJoinRoom') }}</span>
        </DfButton>
      </div>
    </template>
  </section>
</template>
