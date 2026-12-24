<script setup lang="ts">
import { computed } from 'vue'
import { X } from 'lucide-vue-next'
import {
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

const props = defineProps<{ src: string; alt?: string }>()
const emit = defineEmits<{ close: [] }>()
const { t } = useAppLocale()
const isOpen = computed(() => Boolean(props.src))
const overlayStyle = useOverlayLayer(() => isOpen.value)
const label = computed(() => props.alt || t('imagePreview'))

function onOpenChange(next: boolean) {
  if (!next) emit('close')
}

function onOpenAutoFocus(event: Event) {
  event.preventDefault()
  const target = event.target as HTMLElement | null
  target?.focus()
}
</script>

<template>
  <DialogRoot :open="isOpen" @update:open="onOpenChange">
    <DialogPortal>
      <DialogOverlay class="fixed inset-0 z-[var(--z-modal)] bg-black/85" :style="overlayStyle" />
      <DialogContent
        class="fixed inset-0 z-[var(--z-modal)] flex items-center justify-center p-6 outline-none"
        :style="overlayStyle"
        tabindex="-1"
        aria-modal="true"
        :aria-label="label"
        @open-auto-focus="onOpenAutoFocus"
        @click.self="emit('close')"
      >
        <VisuallyHidden>
          <DialogTitle>{{ label }}</DialogTitle>
          <DialogDescription>{{ label }}</DialogDescription>
        </VisuallyHidden>
        <button
          type="button"
          class="absolute top-4 right-4 h-10 w-10 rounded-full bg-white/15 hover:bg-white/25 grid place-items-center text-white cursor-pointer"
          :aria-label="t('close')"
          @click="emit('close')"
        >
          <X class="h-5 w-5" aria-hidden="true" />
        </button>
        <img :src="src" :alt="alt || ''" class="max-h-[90vh] max-w-[92vw] rounded-2xl shadow-2xl object-contain" />
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
