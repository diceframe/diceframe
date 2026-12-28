<script setup lang="ts">
import { Shield } from 'lucide-vue-next'
import { useAppLocale } from '@/lib/i18n'

const { t } = useAppLocale()
</script>

<template>
  <section data-testid="plugin-sandbox-notice" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-1.5">
    <div class="flex items-center gap-1.5 font-semibold text-[var(--accent-strong)]">
      <Shield class="h-3.5 w-3.5" />
      <span>{{ t('pluginSandboxRiskTitle') }}</span>
    </div>
    <p class="text-[11.5px] text-[var(--text-muted)] leading-relaxed">{{ t('pluginSandboxRiskNotice') }}</p>
  </section>
</template>
