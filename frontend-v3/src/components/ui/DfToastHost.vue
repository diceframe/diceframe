<script setup lang="ts">
import { CheckCircle2, AlertTriangle, XCircle, Info, X } from 'lucide-vue-next'
import { useToastStore } from '@/stores/useToastStore'
import DfModal from './DfModal.vue'
import DfButton from './DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

const toast = useToastStore()
const { t } = useAppLocale()
</script>

<template>
  <Teleport to="body">
    <div class="fixed top-15 right-4 z-[var(--z-toast)] flex flex-col gap-2 w-[min(360px,calc(100vw-32px))] pointer-events-none">
      <div
        v-for="item in toast.items"
        :key="item.id"
        :role="item.kind === 'error' || item.kind === 'warning' ? 'alert' : 'status'"
        :aria-live="item.kind === 'error' || item.kind === 'warning' ? 'assertive' : 'polite'"
        aria-atomic="true"
        class="df-liquid-pill pointer-events-auto flex items-start gap-2.5 rounded-2xl px-4 py-3 text-[13.5px]"
      >
        <CheckCircle2 v-if="item.kind === 'success'" class="h-4 w-4 text-[var(--success)] shrink-0 mt-0.5" aria-hidden="true" />
        <AlertTriangle v-else-if="item.kind === 'warning'" class="h-4 w-4 text-[var(--warning)] shrink-0 mt-0.5" aria-hidden="true" />
        <XCircle v-else-if="item.kind === 'error'" class="h-4 w-4 text-[var(--danger)] shrink-0 mt-0.5" aria-hidden="true" />
        <Info v-else class="h-4 w-4 text-[var(--info)] shrink-0 mt-0.5" aria-hidden="true" />
        <span class="flex-1 text-[var(--text-primary)] leading-snug">{{ item.text }}</span>
        <button
          type="button"
          class="h-6 w-6 grid place-items-center rounded-md text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer shrink-0"
          :aria-label="t('close')"
          @click="toast.dismiss(item.id)"
        >
          <X class="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </div>
    </div>
  </Teleport>

  <DfModal
    :open="Boolean(toast.confirmReq)"
    :title="toast.confirmReq?.title"
    width="max-w-md"
    tier="top"
    @close="toast.settleConfirm(false)"
  >
    <p class="text-[13px] text-[var(--text-secondary)] leading-relaxed whitespace-pre-line">
      {{ toast.confirmReq?.content }}
    </p>
    <template #footer>
      <DfButton variant="ghost" @click="toast.settleConfirm(false)">
        {{ toast.confirmReq?.cancelText || t('cancel') }}
      </DfButton>
      <DfButton
        :variant="toast.confirmReq?.danger ? 'danger' : 'primary'"
        @click="toast.settleConfirm(true)"
      >
        {{ toast.confirmReq?.confirmText || t('confirm') }}
      </DfButton>
    </template>
  </DfModal>

  <DfModal
    :open="Boolean(toast.choiceReq)"
    :title="toast.choiceReq?.title"
    width="max-w-md"
    tier="top"
    @close="toast.settleChoice('cancel')"
  >
    <p class="text-[13px] text-[var(--text-secondary)] leading-relaxed whitespace-pre-line">
      {{ toast.choiceReq?.content }}
    </p>
    <template #footer>
      <DfButton variant="ghost" @click="toast.settleChoice('cancel')">
        {{ toast.choiceReq?.cancelText || t('cancel') }}
      </DfButton>
      <DfButton
        v-if="toast.choiceReq?.secondaryText"
        :variant="toast.choiceReq?.secondaryVariant || 'outline'"
        @click="toast.settleChoice('secondary')"
      >
        {{ toast.choiceReq.secondaryText }}
      </DfButton>
      <DfButton
        :variant="toast.choiceReq?.confirmVariant || 'primary'"
        @click="toast.settleChoice('confirm')"
      >
        {{ toast.choiceReq?.confirmText || t('confirm') }}
      </DfButton>
    </template>
  </DfModal>
</template>
