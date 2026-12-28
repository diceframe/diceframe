<script setup lang="ts">
import { computed } from 'vue'
import { X } from 'lucide-vue-next'
import {
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
  VisuallyHidden,
} from 'reka-ui'
import { useAppLocale } from '@/lib/i18n'
import { useOverlayLayer } from '@/composables/useOverlayLayer'

const { t } = useAppLocale()

const SIZE_CLASSES: Record<string, string> = {
  sm: 'max-w-sm',
  md: 'max-w-lg',
  lg: 'max-w-2xl',
  xl: 'max-w-4xl',
  '2xl': 'max-w-5xl',
}

const props = withDefaults(defineProps<{
  open: boolean
  title?: string
  subtitle?: string
  width?: string
  size?: 'sm' | 'md' | 'lg' | 'xl' | '2xl'
  dismissible?: boolean
  tier?: 'modal' | 'top'
}>(), {
  title: '',
  subtitle: '',
  width: '',
  size: 'md',
  dismissible: true,
  tier: 'modal',
})

const overlayStyle = useOverlayLayer(() => props.open, props.tier === 'top' ? '--z-modal-top' : '--z-modal')

const emit = defineEmits<{
  close: []
  'update:open': [value: boolean]
}>()

function onOpenChange(next: boolean) {
  if (!next && !props.dismissible) return
  emit('update:open', next)
  if (!next) emit('close')
}

function preventIfLocked(event: Event) {
  if (!props.dismissible) event.preventDefault()
}

const isCssLength = computed(() => Boolean(props.width && !props.width.startsWith('max-w-')))
const widthClass = computed(() => {
  if (props.width && props.width.startsWith('max-w-')) return props.width
  return SIZE_CLASSES[props.size] || 'max-w-lg'
})
const widthStyle = computed(() => (isCssLength.value ? { maxWidth: props.width } : undefined))
</script>

<template>
  <DialogRoot :open="open" @update:open="onOpenChange">
    <DialogPortal>
      <DialogOverlay class="fixed inset-0 z-[var(--z-modal)] bg-black/32 dark:bg-black/54 backdrop-blur-[2px]" :style="overlayStyle" />
      <DialogContent
        class="fixed left-1/2 top-1/2 z-[var(--z-modal)] -translate-x-1/2 -translate-y-1/2 w-[calc(100vw-1.5rem)] sm:w-[calc(100vw-2rem)] df-liquid-glass rounded-2xl overflow-hidden flex flex-col max-h-[calc(100dvh-1.5rem-env(safe-area-inset-top)-env(safe-area-inset-bottom))] sm:max-h-[88dvh] outline-none"
        :class="widthClass"
        :style="[widthStyle, overlayStyle]"
        @escape-key-down="preventIfLocked"
        @pointer-down-outside="preventIfLocked"
        @interact-outside="preventIfLocked"
      >
        <header v-if="title" class="flex items-start justify-between gap-3 px-4 sm:px-5 py-3 sm:py-3.5 border-b border-[var(--border-subtle)]">
          <div class="min-w-0">
            <DialogTitle class="text-[15px] font-semibold text-[var(--text-primary)] truncate">
              {{ title }}
            </DialogTitle>
            <DialogDescription v-if="subtitle" class="text-xs text-[var(--text-muted)] mt-0.5">
              {{ subtitle }}
            </DialogDescription>
            <VisuallyHidden v-else as-child>
              <DialogDescription>{{ title }}</DialogDescription>
            </VisuallyHidden>
          </div>
          <DialogClose
            v-if="dismissible"
            type="button"
            class="h-9 w-9 sm:h-7 sm:w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer shrink-0"
            :aria-label="t('close')"
          >
            <X class="h-4 w-4" aria-hidden="true" />
          </DialogClose>
        </header>
        <VisuallyHidden v-else>
          <DialogTitle>{{ t('dialogTitle') }}</DialogTitle>
          <DialogDescription>{{ t('dialogContent') }}</DialogDescription>
        </VisuallyHidden>

        <div class="p-4 sm:p-5 overflow-y-auto flex-1 min-h-0">
          <slot />
        </div>
        <footer
          v-if="$slots.footer"
          class="flex flex-wrap items-center justify-end gap-2 px-4 sm:px-5 py-3 border-t border-[var(--border-subtle)] bg-[var(--bg-canvas)]/40"
        >
          <slot name="footer" />
        </footer>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
