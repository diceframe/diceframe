<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { Link2, RefreshCw, Trash2 } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import HandoffCompareList from './HandoffCompareList.vue'
import { handoffApi } from '@/api/endpoints'
import { ApiError, errorMessage } from '@/api/client'
import type { HandoffCompareRow, HandoffPeer, HandoffStrategy } from '@/api/modules/handoff'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  peers: HandoffPeer[]
  loading: boolean
}>()

const emit = defineEmits<{
  reloadPeers: []
  reloadCatalog: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const pairingBusy = ref(false)
const pairForm = reactive({ url: '', code: '', access_password: '', label: '' })
const selectedPeerId = ref('')
const peerCompareRows = ref<HandoffCompareRow[]>([])
const peerCompareMode = ref<'handoff' | 'legacy_compat'>('handoff')
const peerCompareLoading = ref(false)
const peerActionBusy = ref('')

const selectedPeer = computed(() => props.peers.find(p => p.id === selectedPeerId.value) || null)

function isConflictError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 409 || err.code === 'HANDOFF_CONFLICT')
}

async function pairNewPeer() {
  const url = pairForm.url.trim()
  if (!url) {
    toast.error(t('handoffPeerUrlRequired'))
    return
  }
  pairingBusy.value = true
  try {
    const res = await handoffApi.pairPeer({
      url,
      code: pairForm.code.trim() || undefined,
      access_password: pairForm.access_password.trim() || undefined,
      label: pairForm.label.trim() || undefined,
    })
    pairForm.url = ''
    pairForm.code = ''
    pairForm.access_password = ''
    pairForm.label = ''
    toast.success(t('handoffPeerPairedSuccess', { label: res.peer.label || res.peer.url }))
    emit('reloadPeers')
    if (res.peer.id) await compareWithPeer(res.peer.id)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    pairingBusy.value = false
  }
}

async function removePeer(peer: HandoffPeer) {
  const ok = await toast.confirm({
    title: t('handoffPeerDeleteTitle'),
    content: t('handoffPeerDeleteConfirm', { label: peer.label || peer.url }),
    danger: true,
  })
  if (!ok) return
  try {
    await handoffApi.deletePeer(peer.id)
    if (selectedPeerId.value === peer.id) {
      selectedPeerId.value = ''
      peerCompareRows.value = []
    }
    toast.success(t('deleted'))
    emit('reloadPeers')
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function compareWithPeer(peerId: string) {
  selectedPeerId.value = peerId
  peerCompareLoading.value = true
  try {
    const res = await handoffApi.comparePeer(peerId)
    peerCompareMode.value = res.mode === 'legacy_compat' ? 'legacy_compat' : 'handoff'
    peerCompareRows.value = res.items || []
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    peerCompareLoading.value = false
  }
}

async function transferPeerRow(direction: 'pull' | 'push', row: HandoffCompareRow) {
  const peerId = selectedPeerId.value
  if (!peerId) return
  peerActionBusy.value = `${direction}:${row.sync_id}`
  const run = (strategy: HandoffStrategy) =>
    direction === 'pull'
      ? handoffApi.pullPeer(peerId, row.sync_id, strategy)
      : handoffApi.pushPeer(peerId, row.sync_id, strategy)
  try {
    await run('fast_forward')
    toast.success(direction === 'pull' ? t('handoffPullSuccess') : t('handoffPushSuccess'))
    await compareWithPeer(peerId)
    emit('reloadCatalog')
  } catch (err) {
    if (isConflictError(err)) {
      const ok = await toast.confirm({
        title: t('handoffConflictTitle'),
        content: t('handoffConflictOverwriteConfirm'),
        danger: true,
      })
      if (ok) {
        try {
          await run('overwrite')
          toast.success(direction === 'pull' ? t('handoffPullSuccess') : t('handoffPushSuccess'))
          await compareWithPeer(peerId)
          emit('reloadCatalog')
          return
        } catch (retryErr) {
          toast.error(errorMessage(retryErr))
          return
        }
      }
      return
    }
    toast.error(errorMessage(err))
  } finally {
    peerActionBusy.value = ''
  }
}
</script>

<template>
  <div class="space-y-4">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
      <div>
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('handoffPeerPairTitle') }}</h3>
        <p class="text-xs text-[var(--text-muted)] mt-0.5">{{ t('handoffPeerPairDesc') }}</p>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <DfField :label="t('handoffPeerUrlLabel')" required>
          <DfInput v-model="pairForm.url" :placeholder="t('handoffPeerUrlPlaceholder')" />
        </DfField>
        <DfField :label="t('handoffPeerLabelField')">
          <DfInput v-model="pairForm.label" :placeholder="t('handoffPeerLabelPlaceholder')" />
        </DfField>
        <DfField :label="t('handoffPeerCodeLabel')">
          <DfInput v-model="pairForm.code" :placeholder="t('handoffPeerCodePlaceholder')" />
        </DfField>
        <DfField :label="t('handoffPeerPasswordLabel')">
          <DfInput
            v-model="pairForm.access_password"
            type="password"
            :placeholder="t('handoffPeerPasswordPlaceholder')"
          />
        </DfField>
      </div>

      <div class="flex justify-end">
        <DfButton size="sm" variant="primary" :loading="pairingBusy" @click="pairNewPeer">
          <Link2 class="h-3.5 w-3.5" />
          <span>{{ t('handoffPeerPairAction') }}</span>
        </DfButton>
      </div>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('handoffPeersListTitle') }}</h3>
        <DfButton size="xs" :loading="loading" @click="emit('reloadPeers')">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('refresh') }}</span>
        </DfButton>
      </div>

      <DfEmptyState
        v-if="!peers.length"
        :title="t('handoffPeersEmptyTitle')"
        :description="t('handoffPeersEmptyDesc')"
      />

      <div v-else class="space-y-2">
        <div
          v-for="peer in peers"
          :key="peer.id"
          class="rounded-xl border p-3.5 flex flex-wrap items-center justify-between gap-3 transition-colors"
          :class="selectedPeerId === peer.id
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/30'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50'"
        >
          <div class="min-w-0 flex-1 space-y-0.5">
            <div class="flex flex-wrap items-center gap-2">
              <strong class="text-[13.5px] font-semibold text-[var(--text-primary)] truncate">
                {{ peer.label || peer.url }}
              </strong>
              <DfBadge :variant="peer.supports_handoff ? 'success' : 'warning'" size="sm">
                {{ peer.supports_handoff ? t('handoffPeerFullMode') : t('handoffPeerLegacyMode') }}
              </DfBadge>
            </div>
            <p class="text-xs font-mono text-[var(--text-muted)] truncate">{{ peer.url }}</p>
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <DfButton
              size="xs"
              variant="primary"
              :loading="peerCompareLoading && selectedPeerId === peer.id"
              @click="compareWithPeer(peer.id)"
            >
              <RefreshCw class="h-3.5 w-3.5" />
              <span>{{ t('handoffCompareAction') }}</span>
            </DfButton>
            <DfButton
              size="xs"
              variant="danger"
              :aria-label="t('delete')"
              @click="removePeer(peer)"
            >
              <Trash2 class="h-3.5 w-3.5" />
            </DfButton>
          </div>
        </div>
      </div>

      <div v-if="selectedPeer" class="pt-2 space-y-3">
        <DfAlert v-if="peerCompareMode === 'legacy_compat'" variant="warning">
          {{ t('handoffPeerLegacyNotice') }}
        </DfAlert>
        <HandoffCompareList
          :items="peerCompareRows"
          :busy-id="peerActionBusy"
          :legacy-mode="peerCompareMode === 'legacy_compat'"
          @pull="transferPeerRow('pull', $event)"
          @push="transferPeerRow('push', $event)"
        />
      </div>
    </section>
  </div>
</template>
