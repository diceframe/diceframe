<script setup lang="ts">
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { useAppLocale } from '@/lib/i18n'

export interface PlaytestSelection {
  projectId: string
  revision: number
  adventures: { adventure_id: string; name: string }[]
}

defineProps<{ selection: PlaytestSelection | null; busy: boolean }>()
defineEmits<{ close: []; select: [adventureId: string, revision: number] }>()
const { t } = useAppLocale()
</script>

<template>
  <DfModal
    :open="!!selection"
    :title="t('creatorPlaytestSelectAdventure')"
    width="max-w-md"
    @close="$emit('close')"
  >
    <ul v-if="selection" class="space-y-2">
      <li v-for="adventure in selection.adventures" :key="adventure.adventure_id">
        <DfButton
          class="w-full justify-start"
          :disabled="busy"
          @click="$emit('select', adventure.adventure_id, selection.revision)"
        >
          <span class="truncate">{{ adventure.name }}</span>
          <span class="truncate text-xs text-[var(--text-secondary)]">{{ adventure.adventure_id }}</span>
        </DfButton>
      </li>
    </ul>
  </DfModal>
</template>
