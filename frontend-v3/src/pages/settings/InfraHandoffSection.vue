<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Cloud, FileArchive, Laptop } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfTabs from '@/components/ui/DfTabs.vue'
import HandoffFilesPanel from './HandoffFilesPanel.vue'
import HandoffPeersPanel from './HandoffPeersPanel.vue'
import HandoffWebdavPanel from './HandoffWebdavPanel.vue'
import { handoffApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { HandoffCatalogEntry, HandoffPeer } from '@/api/modules/handoff'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

type HandoffChannel = 'files' | 'peers' | 'webdav'

const { t } = useAppLocale()
const toast = useToastStore()

const activeTab = ref<HandoffChannel>('files')
const webdavRef = ref<InstanceType<typeof HandoffWebdavPanel> | null>(null)

const catalog = ref<HandoffCatalogEntry[]>([])
const catalogLoading = ref(false)
const catalogLoaded = ref(false)
const catalogError = ref('')

const peers = ref<HandoffPeer[]>([])
const peersLoading = ref(false)

const tabItems = computed(() => [
  { id: 'files', label: t('handoffTabFiles'), icon: FileArchive, count: catalog.value.length },
  { id: 'peers', label: t('handoffTabPeers'), icon: Laptop, count: peers.value.length },
  { id: 'webdav', label: t('handoffTabWebdav'), icon: Cloud },
])

const isDirty = computed(() => Boolean(webdavRef.value?.isDirty))
const saving = computed(() => Boolean(webdavRef.value?.saving))

async function loadCatalog() {
  catalogLoading.value = true
  catalogError.value = ''
  try {
    const res = await handoffApi.catalog()
    catalog.value = res.games || []
    catalogLoaded.value = true
  } catch (err) {
    catalogError.value = errorMessage(err)
  } finally {
    catalogLoading.value = false
  }
}

async function loadPeers() {
  peersLoading.value = true
  try {
    const res = await handoffApi.listPeers()
    peers.value = res.peers || []
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    peersLoading.value = false
  }
}

async function save(): Promise<boolean> {
  return webdavRef.value ? webdavRef.value.save() : true
}

function resetDrafts() {
  webdavRef.value?.resetDrafts()
}

defineExpose({ isDirty, saving, save, resetDrafts })

onMounted(() => {
  void Promise.all([loadCatalog(), loadPeers()])
})
</script>

<template>
  <div class="space-y-4">
    <DfAlert variant="info" :title="t('handoffUnifiedNoticeTitle')">
      {{ t('handoffUnifiedNoticeDesc') }}
    </DfAlert>

    <DfTabs v-model="activeTab" :items="tabItems" />

    <HandoffFilesPanel
      v-if="activeTab === 'files'"
      :catalog="catalog"
      :loading="catalogLoading"
      :loaded="catalogLoaded"
      :error="catalogError"
      @refresh="loadCatalog"
    />

    <HandoffPeersPanel
      v-else-if="activeTab === 'peers'"
      :peers="peers"
      :loading="peersLoading"
      @reload-peers="loadPeers"
      @reload-catalog="loadCatalog"
    />

    <HandoffWebdavPanel
      v-else
      ref="webdavRef"
      @reload-catalog="loadCatalog"
    />
  </div>
</template>
