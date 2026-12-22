<script setup lang="ts">
import { ref, watch } from 'vue'
import { AlertTriangle, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import type { RuleQuickPreset } from '@/features/rulesets/builderHelper'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  open: boolean
  characterName: string
  sourceRuleName: string
  targetRuleName: string
  presets: RuleQuickPreset[]
  initialPresetId?: string
  requireAuthoritative?: boolean
}>()

const emit = defineEmits<{
  convert: [presetId: string]
  keep: []
  'open-builder': []
  cancel: []
}>()

const { t } = useAppLocale()
const chosenPresetId = ref('')

watch(
  () => [props.open, props.initialPresetId, props.presets] as const,
  ([isOpen]) => {
    if (!isOpen) return
    chosenPresetId.value = props.initialPresetId || props.presets[0]?.id || ''
  },
  { immediate: true },
)
</script>

<template>
  <DfModal :open="open" :title="t('cardRuleMismatchTitle')" size="md" @close="emit('cancel')">
    <div class="space-y-4">
      <div class="rounded-xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)] p-3.5 flex items-start gap-2.5 text-xs">
        <AlertTriangle class="h-4 w-4 text-[var(--warning)] shrink-0 mt-0.5" />
        <div class="space-y-1 text-[var(--text-secondary)] leading-relaxed">
          <strong class="block text-[var(--text-primary)]">{{ characterName || t('player') }}</strong>
          <p>{{ requireAuthoritative ? t('cardRuleAuthRequiredContent', { target: targetRuleName }) : t('cardRuleMismatchContent', { source: sourceRuleName, target: targetRuleName }) }}</p>
          <p>{{ requireAuthoritative ? t('cardRuleAuthRequiredHint') : t('cardConversionNoSilentOverwriteHint') }}</p>
        </div>
      </div>

      <div v-if="presets.length" class="space-y-2">
        <span class="text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
          <Sparkles class="h-3.5 w-3.5" /><span>{{ t('cardConversionPickPreset') }}</span>
        </span>
        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="preset in presets"
            :key="preset.id"
            type="button"
            class="h-8 px-3 rounded-lg border text-xs cursor-pointer transition-colors"
            :class="chosenPresetId === preset.id
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
            @click="chosenPresetId = preset.id"
          >
            {{ preset.name }}
          </button>
        </div>
      </div>
    </div>

    <template #footer>
      <DfButton size="sm" variant="ghost" @click="emit('cancel')">{{ t('cancel') }}</DfButton>
      <DfButton v-if="requireAuthoritative" size="sm" variant="outline" @click="emit('open-builder')">
        <Sparkles class="h-3.5 w-3.5" /><span>{{ t('createSeatRuleBuilder') }}</span>
      </DfButton>
      <DfButton v-else size="sm" variant="outline" @click="emit('keep')">{{ t('cardConversionKeepAsIs') }}</DfButton>
      <DfButton v-if="presets.length" size="sm" variant="primary" :disabled="!chosenPresetId" @click="emit('convert', chosenPresetId)">
        <Sparkles class="h-3.5 w-3.5" /><span>{{ t('cardConversionUsePreset') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>
