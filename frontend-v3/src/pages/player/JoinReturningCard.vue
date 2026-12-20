<script setup lang="ts">
import { ArrowRight } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  returningSeat: PlayerSeat | null
  ruleId: string
}>()

const emit = defineEmits<{ reenter: [] }>()
const { t } = useAppLocale()
</script>

<template>
  <div
    class="rounded-2xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 px-4 py-3.5 flex flex-wrap items-center justify-between gap-3"
    data-testid="join-returning-card"
  >
    <div class="flex items-center gap-3 min-w-0">
      <PortraitImage
        v-if="returningSeat"
        :portrait="returningSeat.character_sheet?.portrait"
        :rule-id="ruleId"
        :seed="returningSeat.user_id"
        :name="returningSeat.character_name"
        :size="42"
        class="shrink-0"
      />
      <div class="min-w-0">
        <div class="text-xs font-bold text-[var(--accent-strong)]">{{ t('joinReturningBanner') }}</div>
        <div v-if="returningSeat" class="text-xs text-[var(--text-primary)] truncate mt-0.5">
          <strong>{{ returningSeat.character_name }}</strong>
          <span class="text-[var(--text-muted)] ml-1.5">
            {{ [returningSeat.character_sheet?.race, returningSeat.character_sheet?.class, `Lv.${returningSeat.character_sheet?.level || 1}`].filter(Boolean).join(' · ') }}
          </span>
        </div>
      </div>
    </div>
    <DfButton size="sm" variant="primary" @click="emit('reenter')">
      <span>{{ t('joinReenterNow') }}</span><ArrowRight class="h-3.5 w-3.5" />
    </DfButton>
  </div>
</template>
