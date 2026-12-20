<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { AlertCircle, ExternalLink, Link2, PlugZap } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { classifyJoinInvitation, joinInvitationErrorKeys } from '@/features/peer/joinInvitation'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  open: boolean
  peerAvailable?: boolean
  /** When true, clicking P2P Connect / Host automatically navigates to /peer if caller does not intercept. */
  autoRoute?: boolean
}>(), {
  peerAvailable: false,
  autoRoute: true,
})

const emit = defineEmits<{
  close: []
  'update:open': [value: boolean]
  peer: [code: string]
  host: []
}>()

const router = useRouter()
const { t } = useAppLocale()
const input = ref('')

const invitation = computed(() => classifyJoinInvitation(input.value))

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) input.value = ''
  },
)

function closeModal() {
  emit('update:open', false)
  emit('close')
}

function handlePeerConnect() {
  if (invitation.value.kind !== 'peer') return
  const code = invitation.value.code
  emit('peer', code)
  closeModal()
  if (props.autoRoute) {
    void router.push({ name: 'peer', query: { mode: 'guest', invite: code } })
  }
}

function handleHostPeer() {
  emit('host')
  closeModal()
  if (props.autoRoute) {
    void router.push({ name: 'peer', query: { mode: 'host' } })
  }
}
</script>

<template>
  <DfModal
    :open="open"
    :title="t('friendJoinTitle')"
    :subtitle="t('friendJoinHint')"
    size="md"
    @close="closeModal"
    @update:open="emit('update:open', $event)"
  >
    <div class="space-y-4">
      <label class="block space-y-1.5">
        <span class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('friendJoinLabel') }}</span>
        <textarea
          v-model="input"
          data-testid="friend-join-input"
          rows="4"
          :placeholder="t('friendJoinPlaceholder')"
          :aria-invalid="invitation.kind === 'invalid'"
          autocomplete="off"
          autocapitalize="off"
          spellcheck="false"
          class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 font-mono text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)] break-all"
        />
      </label>

      <div
        v-if="invitation.kind === 'invalid'"
        class="rounded-xl border border-[color-mix(in_srgb,var(--danger)_35%,transparent)] bg-[var(--danger-soft)] px-3.5 py-2.5 text-xs text-[var(--danger)] flex items-center gap-2"
        role="alert"
      >
        <AlertCircle class="h-4 w-4 shrink-0" />
        <span>{{ t(joinInvitationErrorKeys[invitation.reason]) }}</span>
      </div>

      <div
        v-else-if="invitation.kind === 'link'"
        class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 p-4 space-y-2.5"
        role="status"
      >
        <div class="flex items-center gap-2 text-xs font-semibold text-[var(--accent-strong)]">
          <Link2 class="h-4 w-4 shrink-0" />
          <span>{{ t('friendJoinLinkReady') }}</span>
        </div>
        <p class="font-mono text-xs text-[var(--text-secondary)] break-all">{{ invitation.origin }}</p>
        <a
          data-testid="friend-join-open-link"
          :href="invitation.url"
          target="_blank"
          rel="noopener noreferrer"
          class="inline-flex items-center justify-center gap-1.5 h-9 px-4 rounded-xl bg-[var(--accent)] text-[var(--accent-fg)] text-xs font-semibold hover:brightness-110 transition-all"
        >
          <ExternalLink class="h-3.5 w-3.5" />
          <span>{{ t('friendJoinOpenLink') }}</span>
        </a>
      </div>

      <div
        v-else-if="invitation.kind === 'peer'"
        class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 p-4 space-y-2.5"
        role="status"
      >
        <div class="flex items-center gap-2 text-xs font-semibold text-[var(--accent-strong)]">
          <PlugZap class="h-4 w-4 shrink-0" />
          <span>{{ t('friendJoinPeerReady') }}</span>
        </div>
        <DfButton v-if="peerAvailable" data-testid="friend-join-peer" size="sm" variant="primary" @click="handlePeerConnect">
          <PlugZap class="h-3.5 w-3.5" /><span>{{ t('friendJoinConnect') }}</span>
        </DfButton>
        <p v-else class="text-xs text-[var(--text-muted)]">{{ t('friendJoinPeerUnavailable') }}</p>
      </div>

      <details v-if="peerAvailable" class="pt-3 border-t border-[var(--border-subtle)] text-xs">
        <summary class="cursor-pointer text-[var(--text-muted)] hover:text-[var(--text-primary)] select-none">
          {{ t('friendJoinMoreWays') }}
        </summary>
        <div class="mt-3">
          <DfButton data-testid="friend-join-host" size="sm" variant="outline" @click="handleHostPeer">
            <PlugZap class="h-3.5 w-3.5" /><span>{{ t('friendJoinHost') }}</span>
          </DfButton>
        </div>
      </details>
    </div>

    <template #footer>
      <DfButton size="sm" variant="outline" @click="closeModal">{{ t('close') }}</DfButton>
    </template>
  </DfModal>
</template>
