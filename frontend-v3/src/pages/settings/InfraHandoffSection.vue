<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Cloud, FileArchive, HardDrive, Laptop } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfTabs from '@/components/ui/DfTabs.vue'
import HandoffBackupPanel from './HandoffBackupPanel.vue'
import HandoffFilesPanel from './HandoffFilesPanel.vue'
import HandoffPeersPanel from './HandoffPeersPanel.vue'
import HandoffWebdavPanel from './HandoffWebdavPanel.vue'
import { useHandoffPageGuide } from './useHandoffPageGuide'
import { handoffApi } from '@/api/endpoints'
import { ApiError, errorMessage } from '@/api/client'
import type { HandoffCatalogEntry, HandoffPeer } from '@/api/modules/handoff'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

type HandoffChannel = 'files' | 'peers' | 'webdav' | 'backup'

const { t } = useAppLocale()
const toast = useToastStore()

const activeTab = ref<HandoffChannel>('files')
const webdavRef = ref<InstanceType<typeof HandoffWebdavPanel> | null>(null)
const backendUnsupported = ref(false)
const initialLoadComplete = ref(false)

const catalog = ref<HandoffCatalogEntry[]>([])
const qrAvailable = ref(false)
const catalogLoading = ref(false)
const catalogLoaded = ref(false)
const catalogError = ref('')

const peers = ref<HandoffPeer[]>([])
const peersLoading = ref(false)

useHandoffPageGuide(
  () => activeTab.value,
  () => initialLoadComplete.value && catalogLoaded.value && !backendUnsupported.value,
)

const tabItems = computed(() => [
  { id: 'files', label: t('handoffTabFiles'), icon: FileArchive, count: catalog.value.length },
  { id: 'peers', label: t('handoffTabPeers'), icon: Laptop, count: peers.value.length },
  { id: 'webdav', label: t('handoffTabWebdav'), icon: Cloud },
  { id: 'backup', label: t('handoffTabBackup'), icon: HardDrive },
])

const isDirty = computed(() => Boolean(webdavRef.value?.isDirty))
const saving = computed(() => Boolean(webdavRef.value?.saving))

async function loadCatalog(): Promise<boolean> {
  catalogLoading.value = true
  catalogError.value = ''
  try {
    const res = await handoffApi.catalog()
    catalog.value = res.games || []
    qrAvailable.value = res.qr_transfer === true
    catalogLoaded.value = true
    backendUnsupported.value = false
    return true
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) {
      backendUnsupported.value = true
      catalogLoaded.value = true
      return false
    }
    catalogError.value = errorMessage(err)
    return false
  } finally {
    catalogLoading.value = false
  }
}

async function loadPeers() {
  if (backendUnsupported.value) return
  peersLoading.value = true
  try {
    const res = await handoffApi.listPeers()
    peers.value = res.peers || []
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) {
      backendUnsupported.value = true
      return
    }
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

onMounted(async () => {
  try {
    if (await loadCatalog()) {
      void webdavRef.value?.loadConfig()
      await loadPeers()
    }
  } finally {
    initialLoadComplete.value = true
  }
})
</script>

<template>
  <div class="space-y-4">
    <DfAlert v-if="backendUnsupported" variant="warning" :title="t('handoffBackendUnsupportedTitle')">
      {{ t('handoffBackendUnsupportedDesc') }}
    </DfAlert>

    <template v-else>
      <div data-guide-target="handoff-tabs">
        <DfTabs v-model="activeTab" :items="tabItems" class="grid grid-cols-2 sm:inline-flex" />
      </div>

      <!-- Keep all channel panels mounted with v-show so unsaved WebDAV drafts and LAN comparison state survive tab switches. -->
      <div v-show="activeTab === 'files'" data-guide-target="handoff-panel-files">
        <HandoffFilesPanel
          :catalog="catalog"
          :qr-available="qrAvailable"
          :loading="catalogLoading"
          :loaded="catalogLoaded"
          :error="catalogError"
          @refresh="loadCatalog"
        />
      </div>

      <div v-show="activeTab === 'peers'" data-guide-target="handoff-panel-peers">
        <HandoffPeersPanel
          :peers="peers"
          :loading="peersLoading"
          @reload-peers="loadPeers"
          @reload-catalog="loadCatalog"
        />
      </div>

      <div v-show="activeTab === 'webdav'" data-guide-target="handoff-panel-webdav">
        <HandoffWebdavPanel
          ref="webdavRef"
          @reload-catalog="loadCatalog"
        />
      </div>

      <div v-show="activeTab === 'backup'" data-guide-target="handoff-panel-backup">
        <HandoffBackupPanel :qr-available="qrAvailable" @reload-catalog="loadCatalog" />
      </div>
    </template>
  </div>
</template>
