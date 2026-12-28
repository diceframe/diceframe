<script setup lang="ts">
import { computed } from 'vue'
import { Coins, Compass, Layers, MoreHorizontal, Settings2, Swords, Wrench } from 'lucide-vue-next'
import DfMoreMenu from '@/components/ui/DfMoreMenu.vue'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{ isGm: boolean }>()
const emit = defineEmits<{
  'open-ruleset': []
  'open-workbench': []
  'open-payment': []
  'open-director': []
  'open-preferences': []
}>()

const { t } = useAppLocale()

const items = computed<DfMoreMenuItem[]>(() => {
  const list: DfMoreMenuItem[] = [
    {
      id: 'workbench',
      label: t('playDeepWorkbench'),
      icon: Layers,
      iconClass: 'text-[var(--accent-strong)]',
      onSelect: () => emit('open-workbench'),
    },
    {
      id: 'ruleset',
      label: t('playRulesetTools'),
      icon: Swords,
      iconClass: 'text-[var(--accent-strong)]',
      onSelect: () => emit('open-ruleset'),
    },
  ]
  if (props.isGm) {
    list.push({
      id: 'payment',
      label: t('createPaymentProposal'),
      icon: Coins,
      iconClass: 'text-[var(--accent-strong)]',
      onSelect: () => emit('open-payment'),
    })
    list.push({
      id: 'director',
      label: t('directorSteer'),
      icon: Compass,
      iconClass: 'text-[var(--accent-strong)]',
      class: 'sm:hidden',
      onSelect: () => emit('open-director'),
    })
  }
  list.push({
    id: 'prefs',
    label: t('tabSessionPrefs'),
    icon: Settings2,
    iconClass: 'text-[var(--accent-strong)]',
    onSelect: () => emit('open-preferences'),
  })
  return list
})
</script>

<template>
  <DfMoreMenu :items="items" side="top" width="w-48">
    <template #trigger>
      <button
        type="button"
        class="h-8 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] inline-flex items-center gap-1 cursor-pointer"
        :aria-label="t('moreActions')"
        :title="t('moreActions')"
      >
        <Wrench class="h-3.5 w-3.5" />
        <MoreHorizontal class="h-3 w-3" />
      </button>
    </template>
  </DfMoreMenu>
</template>
