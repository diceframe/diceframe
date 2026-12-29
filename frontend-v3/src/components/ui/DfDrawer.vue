<script setup lang="ts">
import {
  DialogContent,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
  VisuallyHidden,
} from 'reka-ui'
import { cn } from '@/lib/cn'
import { useAppLocale } from '@/lib/i18n'
import { useOverlayLayer } from '@/composables/useOverlayLayer'

const { t } = useAppLocale()

const props = withDefaults(defineProps<{
  open: boolean
  title?: string
  subtitle?: string
  side?: 'left' | 'right'
  width?: string
  contentClass?: string
  overlayClass?: string
  dismissible?: boolean
}>(), {
  title: '',
  subtitle: '',
  side: 'right',
  width: '',
  contentClass: '',
  overlayClass: '',
  dismissible: true,
})

const overlayStyle = useOverlayLayer(() => props.open)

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
</script>

<template>
  <DialogRoot :open="open" @update:open="onOpenChange">
    <DialogPortal>
      <DialogOverlay
        :class="cn(
          'fixed inset-0 z-[var(--z-modal)]',
          overlayClass || 'bg-black/45',
        )"
        :style="overlayStyle"
      />
      <DialogContent
        :class="cn(
          'fixed inset-y-0 z-[var(--z-modal)] flex flex-col outline-none pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)]',
          side === 'left' ? 'left-0 border-r' : 'right-0 border-l',
          'border-[var(--border-default)]',
          width,
          contentClass,
        )"
        :style="overlayStyle"
        aria-modal="true"
        :aria-label="title || t('dialogTitle')"
        @escape-key-down="preventIfLocked"
        @pointer-down-outside="preventIfLocked"
        @interact-outside="preventIfLocked"
      >
        <VisuallyHidden>
          <DialogTitle>{{ title || t('dialogTitle') }}</DialogTitle>
          <DialogDescription>{{ subtitle || t('dialogContent') }}</DialogDescription>
        </VisuallyHidden>
        <slot />
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
