<script setup lang="ts">
import { ref } from 'vue'
import { GitBranch, Lock } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { errorMessage } from '@/api/client'
import { rulesetsApi } from '@/features/rulesets/api'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import type { InlineAdventureChoice, InlineAdventureChoiceOption } from '@/pages/play/playAdventureHelpers'
import { formatLockHint } from './galHelpers'

const props = withDefaults(defineProps<{
  gameKey: string
  choice: InlineAdventureChoice
  isGm?: boolean
  disabled?: boolean
}>(), {
  isGm: false,
  disabled: false,
})

const emit = defineEmits<{
  completed: [choiceId: string, choiceLabel: string]
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const busyChoiceId = ref('')

function isLocked(opt: InlineAdventureChoiceOption): boolean {
  return opt.available === false
}

function lockHintLines(opt: InlineAdventureChoiceOption): string[] {
  if (!isLocked(opt)) return []
  const hints = opt.lock_hints || []
  if (!hints.length) return [t('galChoiceLockedGeneric')]
  return hints.map(h => formatLockHint(h, t))
}

async function handleSelect(opt: InlineAdventureChoiceOption) {
  if (isLocked(opt) || props.disabled || busyChoiceId.value || !props.gameKey) return
  busyChoiceId.value = opt.choice_id
  try {
    await rulesetsApi.submitIntent(props.gameKey, {
      type: props.isGm ? 'adventure.node.complete' : 'adventure.choice.request',
      node_id: props.choice.nodeId,
      choice_id: opt.choice_id,
    })
    emit('completed', opt.choice_id, opt.choice_label || opt.choice_id)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyChoiceId.value = ''
  }
}
</script>

<template>
  <section
    class="pointer-events-auto mx-auto w-full max-w-xl space-y-3 rounded-3xl border border-[var(--border-default)] df-liquid-glass p-4 sm:p-5 shadow-2xl"
    role="group"
    :aria-label="choice.nodeName || t('galChoicePromptTitle')"
    data-testid="gal-choice-overlay"
  >
    <div class="text-center space-y-1">
      <div class="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[var(--accent-strong)]">
        <GitBranch class="h-3.5 w-3.5" aria-hidden="true" />
        <span>{{ t('galChoicePromptTitle') }}</span>
      </div>
      <h2 class="df-display text-base sm:text-lg font-bold text-[var(--text-primary)]">
        {{ choice.nodeName }}
      </h2>
      <p v-if="choice.reason" class="text-xs text-[var(--text-secondary)]">
        {{ choice.reason }}
      </p>
    </div>

    <div class="flex flex-col gap-2.5">
      <div
        v-for="opt in choice.options"
        :key="opt.choice_id"
        class="flex flex-col gap-1"
      >
        <DfButton
          size="lg"
          :variant="isLocked(opt) ? 'outline' : 'default'"
          class="w-full justify-between text-left"
          :class="isLocked(opt) ? 'opacity-65 cursor-not-allowed' : 'hover:border-[var(--accent-border)] hover:bg-[var(--accent-soft)]/50'"
          :disabled="disabled || isLocked(opt) || Boolean(busyChoiceId)"
          :loading="busyChoiceId === opt.choice_id"
          :data-testid="`gal-choice-btn-${opt.choice_id}`"
          @click="handleSelect(opt)"
        >
          <span class="truncate flex-1">{{ opt.choice_label || opt.choice_id }}</span>
          <Lock
            v-if="isLocked(opt)"
            class="h-4 w-4 shrink-0 text-[var(--text-muted)]"
            aria-hidden="true"
          />
        </DfButton>
        <p
          v-for="(line, hIdx) in lockHintLines(opt)"
          :key="`${opt.choice_id}-hint-${hIdx}`"
          class="px-3 text-[11.5px] text-[var(--warning)]"
          :data-testid="`gal-choice-lock-${opt.choice_id}`"
        >
          {{ line }}
        </p>
      </div>
    </div>
  </section>
</template>
