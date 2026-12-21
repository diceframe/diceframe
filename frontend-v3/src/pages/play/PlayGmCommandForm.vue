<script setup lang="ts">
import { computed, ref } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  gameKey: string
  disabled?: boolean
}>()

const emit = defineEmits<{
  ran: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const command = ref('')
const busy = ref(false)
const helpOpen = ref(false)

const numericExamples = computed(() => [
  t('gmCommandHelpExampleHeal'),
  t('gmCommandHelpExampleDeduct'),
  t('gmCommandHelpExampleSelfStat'),
])

const reviveExamples = computed(() => [
  t('gmCommandHelpExampleRevive'),
  t('gmCommandHelpExampleReviveNatural'),
])

async function run() {
  const text = command.value.trim()
  if (!props.gameKey || !text || busy.value || props.disabled) return
  busy.value = true
  try {
    const res = await gamesApi.gmCommand(props.gameKey, text)
    command.value = ''
    const message = typeof res.message === 'string' && res.message.trim() ? res.message : t('settingsSaved')
    toast.success(message)
    emit('ran')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

function onEnter(e: KeyboardEvent) {
  if (e.isComposing || e.keyCode === 229) return
  e.preventDefault()
  void run()
}
</script>

<template>
  <div class="space-y-1.5">
    <div class="flex gap-2">
      <DfInput
        v-model="command"
        :placeholder="t('gmCommandPlaceholder')"
        :aria-label="t('gmGroupHostCommand')"
        :disabled="disabled || busy"
        class="placeholder:text-[var(--text-secondary)]"
        @keydown.enter="onEnter"
      />
      <DfButton size="md" variant="outline" :loading="busy" :disabled="disabled || busy || !command.trim()" @click="run">
        {{ t('gmCommandRun') }}
      </DfButton>
    </div>
    <div class="flex items-start justify-between gap-2">
      <p class="text-[11px] leading-relaxed text-[var(--text-secondary)]">{{ t('gmCommandHint') }}</p>
      <button
        type="button"
        data-testid="gm-command-more"
        class="shrink-0 text-[11px] font-medium text-[var(--accent-strong)] hover:underline cursor-pointer"
        @click="helpOpen = true"
      >
        {{ t('gmCommandMore') }}
      </button>
    </div>
  </div>

  <DfModal :open="helpOpen" :title="t('gmCommandHelpTitle')" size="lg" @update:open="helpOpen = $event">
    <div class="space-y-4 text-xs leading-relaxed text-[var(--text-secondary)]" data-testid="gm-command-help">
      <p>{{ t('gmCommandHelpIntro') }}</p>

      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-2">
        <h3 class="font-semibold text-[var(--text-primary)]">{{ t('gmCommandHelpNumericTitle') }}</h3>
        <p>{{ t('gmCommandHelpNumericDesc') }}</p>
        <div class="flex flex-wrap gap-1.5">
          <code
            v-for="example in numericExamples"
            :key="example"
            class="px-2 py-1 rounded-lg bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[11px] text-[var(--text-primary)]"
          >
            {{ example }}
          </code>
        </div>
      </section>

      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-2">
        <h3 class="font-semibold text-[var(--text-primary)]">{{ t('gmCommandHelpReviveTitle') }}</h3>
        <p>{{ t('gmCommandHelpReviveDesc') }}</p>
        <div class="flex flex-wrap gap-1.5">
          <code
            v-for="example in reviveExamples"
            :key="example"
            class="px-2 py-1 rounded-lg bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[11px] text-[var(--text-primary)]"
          >
            {{ example }}
          </code>
        </div>
      </section>

      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-2">
        <h3 class="font-semibold text-[var(--text-primary)]">{{ t('gmCommandHelpDirectiveTitle') }}</h3>
        <p>{{ t('gmCommandHelpDirectiveDesc') }}</p>
        <code class="block px-2 py-1 rounded-lg bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[11px] text-[var(--text-primary)]">
          {{ t('gmCommandHelpExampleDirective') }}
        </code>
      </section>

      <p class="text-[11px] text-[var(--text-muted)] pt-1 border-t border-[var(--border-subtle)]">
        {{ t('gmCommandHelpAside') }}
      </p>
    </div>
    <template #footer>
      <DfButton variant="primary" @click="helpOpen = false">{{ t('close') }}</DfButton>
    </template>
  </DfModal>
</template>
