<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { BookOpenText, Link2 } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfTabs, { type DfTabItem } from '@/components/ui/DfTabs.vue'
import { useAppLocale } from '@/lib/i18n'
import type { WorkbenchSourceAuthoringDescriptor } from './api'
import WorkbenchBatchRefsPanel from './WorkbenchBatchRefsPanel.vue'
import WorkbenchSourceBlocksPanel from './WorkbenchSourceBlocksPanel.vue'

const props = defineProps<{
  plan: Record<string, unknown>
  descriptor: WorkbenchSourceAuthoringDescriptor | null
  disabled: boolean
}>()

const { t } = useAppLocale()
const activeTab = ref('blocks')
const tabs = computed<DfTabItem[]>(() => [
  { id: 'blocks', label: t('importWorkbenchSourceTabBlocks'), icon: BookOpenText },
  { id: 'refs', label: t('importWorkbenchSourceTabRefs'), icon: Link2 },
])
const sharedPending = computed(() =>
  props.descriptor?.shared_references?.status === 'pending-r1-6',
)

watch(tabs, (items) => {
  if (!items.some(item => item.id === activeTab.value)) activeTab.value = items[0].id
}, { immediate: true })
</script>

<template>
  <div class="space-y-4">
    <DfAlert v-if="sharedPending" variant="info">{{ t('importWorkbenchSharedPending') }}</DfAlert>
    <DfTabs v-model="activeTab" :items="tabs" size="sm" />
    <WorkbenchSourceBlocksPanel
      v-if="activeTab === 'blocks'"
      :plan="plan"
      :descriptor="descriptor"
      :disabled="disabled"
    />
    <WorkbenchBatchRefsPanel
      v-else
      :plan="plan"
      :descriptor="descriptor"
      :disabled="disabled"
    />
  </div>
</template>
