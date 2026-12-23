<script setup lang="ts">
import { computed, ref } from 'vue'
import { X } from 'lucide-vue-next'
import { useOverlayA11y } from '@/composables'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{ src: string; alt?: string }>()
const emit = defineEmits<{ close: [] }>()
const { t } = useAppLocale()
const dialogEl = ref<HTMLElement | null>(null)
const isOpen = computed(() => Boolean(props.src))

useOverlayA11y({
  active: isOpen,
  container: dialogEl,
  onClose: () => emit('close'),
  trapFocus: true,
})
</script>

<template>
  <Teleport to="body">
    <div
      v-if="src"
      ref="dialogEl"
      role="dialog"
      aria-modal="true"
      :aria-label="alt || t('imagePreview')"
      tabindex="-1"
      class="fixed inset-0 z-[var(--z-modal)] bg-black/85 flex items-center justify-center p-6 outline-none"
      @click.self="emit('close')"
    >
      <button
        type="button"
        class="absolute top-4 right-4 h-10 w-10 rounded-full bg-white/15 hover:bg-white/25 grid place-items-center text-white cursor-pointer"
        :aria-label="t('close')"
        @click="emit('close')"
      >
        <X class="h-5 w-5" aria-hidden="true" />
      </button>
      <img :src="src" :alt="alt || ''" class="max-h-[90vh] max-w-[92vw] rounded-2xl shadow-2xl object-contain" />
    </div>
  </Teleport>
</template>
