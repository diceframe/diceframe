<script setup lang="ts">
import { ref } from 'vue'
import DfModal from '@/components/ui/DfModal.vue'
import { useAppLocale } from '@/lib/i18n'

const { t } = useAppLocale()
const open = ref(false)
const tab = ref<'portable' | 'docker' | 'source'>('portable')
</script>

<template>
  <button
    type="button"
    class="text-xs font-medium text-[var(--text-muted)] hover:text-[var(--accent-strong)] transition-colors cursor-pointer"
    @click="open = true"
  >
    {{ t('accessHelpOpen') }}
  </button>

  <DfModal :open="open" :title="t('accessHelpTitle')" width="max-w-lg" @close="open = false">
    <div class="space-y-4 text-xs leading-relaxed text-[var(--text-secondary)]">
      <p>{{ t('accessHelpIntro') }}</p>

      <div class="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 gap-1">
        <button
          v-for="item in ([
            { id: 'portable', label: t('accessHelpTabPortable') },
            { id: 'docker', label: t('accessHelpTabDocker') },
            { id: 'source', label: t('accessHelpTabSource') },
          ] as const)"
          :key="item.id"
          type="button"
          class="h-7 px-3 rounded-lg text-xs font-medium cursor-pointer transition-colors"
          :class="tab === item.id ? 'bg-[var(--bg-surface-1)] text-[var(--accent-strong)] shadow-xs' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
          @click="tab = item.id"
        >
          {{ item.label }}
        </button>
      </div>

      <ol v-if="tab === 'portable'" class="list-decimal pl-5 space-y-2">
        <li>{{ t('accessHelpPortableStep1') }}</li>
        <li>{{ t('accessHelpPortableStep2') }}</li>
        <li>
          {{ t('accessHelpPortableStep3') }}
          <code class="block mt-1.5 px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface-2)] font-mono text-[11.5px] text-[var(--accent-strong)] select-all">data\access_token.txt</code>
        </li>
      </ol>

      <ol v-else-if="tab === 'docker'" class="list-decimal pl-5 space-y-2">
        <li>
          {{ t('accessHelpDockerStep1') }}
          <code class="block mt-1.5 px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface-2)] font-mono text-[11.5px] text-[var(--accent-strong)] select-all">docker logs diceframe-web</code>
          <code class="block mt-1.5 px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface-2)] font-mono text-[11.5px] text-[var(--accent-strong)] select-all">docker logs diceframe</code>
        </li>
        <li>{{ t('accessHelpDockerStep2') }}</li>
      </ol>

      <ol v-else class="list-decimal pl-5 space-y-2">
        <li>{{ t('accessHelpSourceStep1') }}</li>
        <li>{{ t('accessHelpSourceStep2') }}</li>
      </ol>

      <p class="pt-2 border-t border-[var(--border-subtle)] text-[var(--text-muted)]">{{ t('accessHelpEnvToken') }}</p>
      <p class="text-[var(--text-muted)]">
        {{ t('accessHelpGone') }} {{ t('resetPasswordHintBefore') }}
        <code class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] font-mono text-[11px] text-[var(--accent-strong)]">data/reset_access_password.txt</code>{{ t('resetPasswordHintAfter') }}
      </p>
      <p class="pt-2 border-t border-[var(--border-subtle)] text-[var(--text-muted)]">{{ t('accessHelpPlayerNote') }}</p>
    </div>
  </DfModal>
</template>
