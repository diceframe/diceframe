<script setup lang="ts">
import { Copy, KeyRound } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import BotBindPanel from '@/components/common/BotBindPanel.vue'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  open: boolean
  password?: string
  gameKey?: string
  bindQqGroup?: boolean
}>(), {
  password: '',
  gameKey: '',
  bindQqGroup: false,
})

const emit = defineEmits<{ confirm: [] }>()
const { t } = useAppLocale()
const toast = useToastStore()

async function copyPassword() {
  if (!props.password) return
  if (await copyToClipboard(props.password)) toast.success(t('copied'))
}
</script>

<template>
  <DfModal :open="open" :title="t(bindQqGroup ? 'createSuccessTitle' : 'roomPassword')" :size="bindQqGroup ? 'lg' : 'sm'" @close="emit('confirm')">
    <div class="space-y-4">
      <div v-if="password" class="space-y-3">
        <div class="flex items-start gap-2.5 text-xs text-[var(--text-secondary)] leading-relaxed">
          <KeyRound class="h-4 w-4 text-[var(--accent-strong)] shrink-0 mt-0.5" />
          <p>{{ t('roomPasswordGenerated', { pwd: password }) }}</p>
        </div>
        <div class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 p-3 flex items-center justify-between gap-2">
          <code class="font-mono text-sm font-bold text-[var(--text-primary)] select-all break-all">{{ password }}</code>
          <DfButton size="xs" variant="outline" @click="copyPassword">
            <Copy class="h-3.5 w-3.5" /><span>{{ t('copy') }}</span>
          </DfButton>
        </div>
      </div>
      <div v-if="bindQqGroup && gameKey && open" class="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3">
        <strong class="block text-xs font-semibold text-[var(--text-primary)]">{{ t('createSuccessBindTitle') }}</strong>
        <BotBindPanel :game-key="gameKey" auto-generate />
      </div>
    </div>
    <template #footer>
      <DfButton size="sm" variant="primary" @click="emit('confirm')">{{ t('enterGame') }}</DfButton>
    </template>
  </DfModal>
</template>
