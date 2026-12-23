<script setup lang="ts">
import DfButton from '@/components/ui/DfButton.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

const open = defineModel<boolean>('open', { required: true })
const file = defineModel<File | null>('file', { required: true })
const target = defineModel<'shared' | 'npc'>('target', { required: true })
const world = defineModel<string>('world', { required: true })
const embedded = defineModel<boolean>('embedded', { required: true })

defineProps<{
  importing: boolean
  worlds: WorldSummary[]
}>()

const emit = defineEmits<{
  submit: []
}>()

const { t } = useAppLocale()

function close() {
  open.value = false
}
</script>

<template>
  <!-- SillyTavern / Card Import Modal with NPC Target World Picker -->
  <DfModal :open="open" :title="t('import')" width="max-w-md" @close="close">
    <div class="space-y-3 text-xs">
      <DfFilePicker v-model:file="file" accept=".json,.png,.zip,application/json,image/png,application/zip" />
      <div class="flex gap-2">
        <button type="button" class="flex-1 h-8 rounded-lg border cursor-pointer" :class="target === 'shared' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'" @click="target = 'shared'">{{ t('sharedCharacterLibrary') }}</button>
        <button type="button" class="flex-1 h-8 rounded-lg border cursor-pointer" :class="target === 'npc' ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'" @click="target = 'npc'">NPC</button>
      </div>
      <div v-if="target === 'npc'" class="space-y-1">
        <label class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('tavernImportTargetWorld') }}</label>
        <DfSelect v-model="world" size="sm">
          <option value="">{{ t('tavernImportPickWorld') }}</option>
          <option v-for="w in worlds" :key="String(w.id || w.world_id)" :value="String(w.id || w.world_id)">
            {{ w.name || w.world_name || w.id }}
          </option>
        </DfSelect>
        <p v-if="!worlds.length" class="text-[11px] text-[var(--text-muted)]">{{ t('tavernImportNoWorlds') }}</p>
      </div>
      <label class="inline-flex items-center gap-2 cursor-pointer">
        <input v-model="embedded" type="checkbox" class="accent-[var(--accent)]" />
        <span>{{ t('lorebook') }}</span>
      </label>
    </div>
    <template #footer>
      <DfButton variant="ghost" @click="close">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="importing" :disabled="!file || (target === 'npc' && !world)" @click="emit('submit')">{{ t('import') }}</DfButton>
    </template>
  </DfModal>
</template>
