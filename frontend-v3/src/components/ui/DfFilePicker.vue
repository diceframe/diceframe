<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { FileUp, X } from 'lucide-vue-next'
import DfButton from './DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  accept?: string
  disabled?: boolean
  buttonLabel?: string
  placeholder?: string
  file?: File | null
}>(), {
  accept: '',
  disabled: false,
  file: null,
})

const emit = defineEmits<{
  'update:file': [file: File | null]
  change: [file: File | null]
}>()

const { t } = useAppLocale()
const inputRef = ref<HTMLInputElement | null>(null)
const dragOver = ref(false)

const sizeLabel = computed(() => {
  const f = props.file
  if (!f) return ''
  if (f.size < 1024) return `${f.size} B`
  if (f.size < 1024 * 1024) return `${(f.size / 1024).toFixed(1)} KB`
  return `${(f.size / (1024 * 1024)).toFixed(2)} MB`
})

function pickFile(next: File | null) {
  emit('update:file', next)
  emit('change', next)
}

function onInputChange(ev: Event) {
  const el = ev.target as HTMLInputElement
  pickFile(el.files?.[0] || null)
}

function onDrop(ev: DragEvent) {
  dragOver.value = false
  if (props.disabled) return
  const next = ev.dataTransfer?.files?.[0] || null
  if (next) pickFile(next)
}

function clear() {
  if (inputRef.value) inputRef.value.value = ''
  pickFile(null)
}

watch(() => props.file, (next) => {
  if (!next && inputRef.value) inputRef.value.value = ''
})
</script>

<template>
  <div
    class="rounded-xl border border-dashed p-3 transition-colors flex flex-wrap items-center justify-between gap-2.5 text-xs"
    :class="dragOver
      ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/35'
      : 'border-[var(--border-default)] bg-[var(--bg-surface-2)]/55'"
    @dragover.prevent="dragOver = !disabled"
    @dragleave.prevent="dragOver = false"
    @drop.prevent="onDrop"
  >
    <input
      ref="inputRef"
      type="file"
      :accept="accept"
      :disabled="disabled"
      class="hidden"
      @change="onInputChange"
    />

    <div class="flex items-center gap-2.5 min-w-0 flex-1">
      <DfButton
        size="xs"
        variant="accent-soft"
        :disabled="disabled"
        @click="inputRef?.click()"
      >
        <FileUp class="h-3.5 w-3.5" />
        <span>{{ buttonLabel || t('chooseFileBtn') }}</span>
      </DfButton>
      <div class="min-w-0 flex-1">
        <div v-if="file" class="font-medium text-[var(--text-primary)] truncate">{{ file.name }}</div>
        <div v-if="file && sizeLabel" class="text-[10.5px] font-mono text-[var(--text-muted)]">{{ sizeLabel }}</div>
        <span v-else class="text-[var(--text-muted)] truncate block">{{ placeholder || t('noFileSelectedHint') }}</span>
      </div>
    </div>

    <button
      v-if="file && !disabled"
      type="button"
      class="h-6 w-6 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] hover:bg-[var(--bg-hover)] cursor-pointer shrink-0"
      :title="t('clear')"
      @click="clear"
    >
      <X class="h-3.5 w-3.5" />
    </button>
  </div>
</template>
