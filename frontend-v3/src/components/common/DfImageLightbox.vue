<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { X } from 'lucide-vue-next'

const props = defineProps<{ src: string; alt?: string }>()
const emit = defineEmits<{ close: [] }>()

function onKey(e: KeyboardEvent) {
  if (props.src && e.key === 'Escape') emit('close')
}

onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <Teleport to="body">
    <div
      v-if="src"
      class="fixed inset-0 z-50 bg-black/85 flex items-center justify-center p-6"
      @click.self="emit('close')"
    >
      <button
        type="button"
        class="absolute top-4 right-4 h-10 w-10 rounded-full bg-white/15 hover:bg-white/25 grid place-items-center text-white cursor-pointer"
        @click="emit('close')"
      >
        <X class="h-5 w-5" />
      </button>
      <img :src="src" :alt="alt || ''" class="max-h-[90vh] max-w-[92vw] rounded-2xl shadow-2xl object-contain" />
    </div>
  </Teleport>
</template>
