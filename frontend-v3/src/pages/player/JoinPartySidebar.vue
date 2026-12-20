<script setup lang="ts">
import { ref } from 'vue'
import { ArrowRight, HelpCircle, Users } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  party: PlayerSeat[]
  ruleId: string
  ruleDisplayName: string
  busy?: boolean
}>()

const emit = defineEmits<{
  'claim-seat': [rawInput: string]
}>()

const { t } = useAppLocale()
const pasteValue = ref('')

function controlLabel(mode?: string): string {
  if (mode === 'ai') return t('seatControlAi')
  if (mode === 'unclaimed') return t('seatControlUnclaimed')
  return t('seatControlHuman')
}

function submitPaste() {
  const val = pasteValue.value.trim()
  if (!val) return
  emit('claim-seat', val)
}
</script>

<template>
  <aside class="df-liquid-glass rounded-3xl p-5 space-y-4">
    <div class="space-y-3.5">
      <div class="flex items-center justify-between gap-2 pb-2.5 border-b border-[var(--border-subtle)]">
        <span class="text-xs font-bold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
          <Users class="h-4 w-4" />{{ t('partyPreviewTitle') }}
        </span>
        <span class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[11px] font-mono text-[var(--accent-strong)]">{{ party.length }}</span>
      </div>
      <p v-if="ruleDisplayName" class="text-[11px] font-mono text-[var(--text-muted)]">{{ ruleDisplayName }}</p>
      <p v-if="!party.length" class="py-6 text-center text-xs text-[var(--text-muted)]">{{ t('noCharacters') }}</p>
      <div v-else class="space-y-2.5 max-h-[380px] overflow-y-auto">
        <article v-for="p in party" :key="p.user_id" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/80 p-3 flex items-center gap-3">
          <PortraitImage :portrait="p.character_sheet?.portrait" :rule-id="ruleId" :seed="p.user_id" :name="p.character_name" :size="38" />
          <div class="min-w-0 flex-1 space-y-0.5">
            <div class="flex items-center justify-between gap-1.5">
              <strong class="text-xs font-bold text-[var(--text-primary)] truncate">{{ p.character_name }}</strong>
              <span class="text-[10.5px] px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold shrink-0">Lv.{{ p.character_sheet?.level || 1 }}</span>
            </div>
            <p class="text-[11px] text-[var(--text-muted)] truncate">
              {{ [p.character_sheet?.race, p.character_sheet?.class].filter(Boolean).join(' · ') }}
              <span v-if="p.control?.mode"> · {{ controlLabel(p.control.mode) }}</span>
            </p>
            <p v-if="p.character_sheet?.max_hp" class="text-[11px] font-mono text-[var(--text-secondary)]">
              HP {{ p.character_sheet.hp }} / {{ p.character_sheet.max_hp }}
            </p>
          </div>
        </article>
      </div>
    </div>

    <!-- Plain-language takeover / cross-device rejoin help -->
    <div class="pt-3 border-t border-[var(--border-subtle)] space-y-2.5 text-xs">
      <div class="flex items-start gap-2 text-[var(--text-secondary)]">
        <HelpCircle class="h-4 w-4 text-[var(--accent-strong)] shrink-0 mt-0.5" />
        <div class="space-y-1">
          <p class="font-semibold text-[var(--text-primary)]">{{ t('joinTakeoverHelpTitle') }}</p>
          <p class="text-[11.5px] leading-relaxed text-[var(--text-muted)]">{{ t('joinTakeoverHelpBody') }}</p>
        </div>
      </div>

      <details class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 px-3 py-2">
        <summary class="cursor-pointer select-none text-[11.5px] font-medium text-[var(--text-secondary)] hover:text-[var(--accent-strong)]">
          {{ t('joinTakeoverPasteSummary') }}
        </summary>
        <div class="mt-2.5 space-y-2">
          <DfInput
            v-model="pasteValue"
            :placeholder="t('joinTakeoverPastePlaceholder')"
            @keydown.enter.prevent="submitPaste"
          />
          <DfButton size="xs" variant="accent-soft" class="w-full" :loading="busy" :disabled="!pasteValue.trim()" @click="submitPaste">
            <span>{{ t('joinTakeoverSubmit') }}</span><ArrowRight class="h-3.5 w-3.5" />
          </DfButton>
        </div>
      </details>
    </div>
  </aside>
</template>
