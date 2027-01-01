<script setup lang="ts">
import { computed, ref } from 'vue'
import { CheckCircle2, Clock3, LoaderCircle, RefreshCw, ScanLine } from 'lucide-vue-next'
import DfQrCode from '@/components/common/DfQrCode.vue'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfModal from '@/components/ui/DfModal.vue'
import type { QrPreview, QrShareOptions } from '@/api/modules/handoff'
import { useHandoffQr } from '@/composables/useHandoffQr'
import { useAppLocale } from '@/lib/i18n'
import { formatRuntimeBytes } from './settingsFormat'

const props = defineProps<{ kind: QrShareOptions['kind'] }>()
const emit = defineEmits<{ received: [file: File, preview: QrPreview | null] }>()
const { t } = useAppLocale()
const { repairFirewall, repairing, repairResult, mode, offer, state, remaining, video, busy, error, nativeAndroidScan, close, share, renew, scan, scanImage } =
  useHandoffQr(props.kind, (file, preview) => emit('received', file, preview))
const label = ref('')
const detail = ref('')
const title = computed(() => {
  if (mode.value === 'scan') return props.kind === 'game' ? t('handoffQrReceiveGame') : t('handoffQrReceiveBackup')
  return props.kind === 'game' ? t('handoffQrSendGame') : t('handoffQrSendBackup')
})
function send(options: QrShareOptions, name: string, summary = '') {
  label.value = name
  detail.value = summary
  void share(options)
}
defineExpose({ send, scan })
</script>

<template>
  <DfModal :open="!!mode" :title="title" width="max-w-sm" @close="close">
    <div class="space-y-4 text-center text-sm text-[var(--text-secondary)]">
      <DfAlert v-if="error" variant="danger" class="text-left" role="alert">
        {{ error }}
      </DfAlert>
      <div v-if="busy || state === 'sending' && mode === 'send'" class="flex items-center justify-center gap-2 py-6" role="status">
        <LoaderCircle class="size-5 animate-spin text-[var(--accent-strong)]" />
        {{ mode === 'send' && busy ? t('handoffQrPreparing') : t('handoffQrMoving') }}
      </div>
      <template v-else-if="offer && state === 'waiting'">
        <div class="space-y-1">
          <strong class="block break-words text-[var(--text-primary)]">{{ label }}</strong>
          <p v-if="detail" class="text-xs">{{ detail }}</p>
          <p class="text-xs">{{ formatRuntimeBytes(offer.size) }} · {{ t('handoffQrEncrypted') }}</p>
        </div>
        <DfQrCode :value="offer.code" :size="244" :aria-label="title" class="mx-auto h-auto max-w-full" />
        <div class="inline-flex items-center gap-1.5 text-[var(--accent-strong)] text-xs tabular-nums">
          <Clock3 class="size-4" />
          {{ t('handoffQrTime', { seconds: remaining }) }}
        </div>
        <p class="text-xs leading-relaxed">{{ t('handoffQrHint', {
          action: kind === 'game' ? t('handoffQrReceiveGame') : t('handoffQrReceiveBackup'),
        }) }}</p>
        <DfSelect
          v-if="offer.addresses.length > 1"
          :model-value="offer.host"
          :aria-label="t('handoffQrNetwork')"
          :options="offer.addresses.map(value => ({ value, label: t('handoffQrNetwork') + ' · ' + value }))"
          @update:model-value="renew"
        />
        <DfAlert v-if="offer.port && offer.ttl - remaining >= 10" variant="warning" class="space-y-2 text-left">
          <p>{{ t('handoffQrWaitingNetwork', { host: offer.host, port: offer.port }) }}</p>
          <template v-if="offer.firewall_command">
            <p>{{ t('handoffQrWindowsFirewall') }}</p>
            <details>
              <summary class="cursor-pointer">{{ t('handoffQrReviewCommand') }}</summary>
              <code class="block max-h-32 overflow-auto select-all break-all">{{ offer.firewall_command }}</code>
            </details>
            <DfButton
              v-if="repairResult !== true" size="sm" variant="outline" data-testid="qr-firewall"
              :disabled="repairing" :loading="repairing" @click="repairFirewall"
            >
              {{ t('handoffQrRepair') }}
            </DfButton>
            <p v-if="repairResult !== undefined" role="status">
              {{ repairResult ? t('handoffQrRepaired') : t('handoffQrRepairSkipped') }}
            </p>
          </template>
        </DfAlert>
      </template>
      <template v-else-if="offer">
        <CheckCircle2 v-if="state === 'sent'" class="size-10 mx-auto text-[var(--accent-strong)]" />
        <DfAlert v-if="state === 'failed'" variant="danger" class="text-left" role="alert">
          {{ t('handoffQrExpired') }}
        </DfAlert>
        <p v-else role="status">{{ state === 'sent' ? t('handoffQrSent') : t('handoffQrExpired') }}</p>
      </template>
      <template v-else-if="mode === 'scan'">
        <video v-if="!nativeAndroidScan" v-show="!error" ref="video" muted playsinline class="w-full aspect-square rounded-xl bg-[var(--bg-canvas)] object-contain" />
        <p class="text-xs leading-relaxed">{{ t('handoffQrScanHint') }}</p>
        <DfFilePicker accept="image/*" :button-label="t('handoffQrImage')" :placeholder="t('handoffQrImageHint')" @update:file="scanImage" />
      </template>
    </div>
    <template #footer>
      <DfButton size="sm" @click="close">{{ state === 'waiting' && mode === 'send' ? t('cancel') : t('close') }}</DfButton>
      <DfButton v-if="mode === 'send' && !busy && state !== 'sending' && state !== 'sent'" size="sm" variant="primary" @click="renew()">
        <RefreshCw class="size-4" />{{ t('handoffQrRenew') }}
      </DfButton>
      <DfButton v-if="mode === 'scan' && error && !busy" size="sm" variant="primary" @click="scan">
        <ScanLine class="size-4" />{{ t('retry') }}
      </DfButton>
    </template>
  </DfModal>
</template>
