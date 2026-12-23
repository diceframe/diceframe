<script setup lang="ts">
import { computed } from 'vue'
import { Loader2, MoreHorizontal } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfPopover from '@/components/ui/DfPopover.vue'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  items: DfMoreMenuItem[]
  label?: string
  align?: 'start' | 'center' | 'end'
  side?: 'top' | 'right' | 'bottom' | 'left'
  width?: string
  size?: 'xs' | 'sm' | 'md'
  variant?: 'default' | 'primary' | 'accent-soft' | 'ghost' | 'danger' | 'outline'
  iconOnly?: boolean
  busy?: boolean
}>(), {
  label: '',
  align: 'end',
  side: 'bottom',
  width: 'w-48',
  size: 'xs',
  variant: 'outline',
  iconOnly: false,
  busy: false,
})

const open = defineModel<boolean>('open', { default: false })
const { t } = useAppLocale()
const triggerLabel = computed(() => props.label || t('moreActions'))

function choose(item: DfMoreMenuItem): void {
  if (item.disabled) return
  open.value = false
  void item.onSelect()
}
</script>

<template>
  <DfPopover v-model:open="open" :align="align" :side="side" :width="width">
    <template #trigger>
      <slot name="trigger">
        <DfButton :size="size" :variant="variant" :aria-label="triggerLabel" :loading="busy">
          <MoreHorizontal class="h-3.5 w-3.5" />
          <span v-if="!iconOnly">{{ triggerLabel }}</span>
        </DfButton>
      </slot>
    </template>
    <div class="space-y-0.5">
      <template v-for="item in items" :key="item.id">
        <div v-if="item.dividerBefore" class="my-1 border-t border-[var(--border-subtle)]" />
        <button
          type="button"
          :disabled="item.disabled || item.busy"
          :aria-busy="item.busy ? 'true' : undefined"
          class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs disabled:opacity-45 disabled:pointer-events-none cursor-pointer"
          :class="[
            item.class,
            item.danger
              ? 'text-[var(--danger)] hover:bg-[var(--danger-soft)]'
              : 'text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]',
          ]"
          @click="choose(item)"
        >
          <Loader2 v-if="item.busy" class="h-3.5 w-3.5 animate-spin shrink-0" aria-hidden="true" />
          <component :is="item.icon" v-else-if="item.icon" class="h-3.5 w-3.5" :class="item.iconClass" />
          <span>{{ item.label }}</span>
        </button>
      </template>
      <slot />
    </div>
  </DfPopover>
</template>
