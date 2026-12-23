import { ref } from 'vue'
import {
  addLibraryAssetOnServer,
  deleteLibraryAssetOnServer,
  fetchAssetLibraryOnServer,
  fetchTownWardrobe,
  importAssetPackOnServer,
  type TownAssetPackSummary,
  type TownLibraryItem,
} from '../api'
import type { TownCopy } from '../copy'
import { townSound } from '../sound'
import type { TownWardrobeItem } from '../types'

export interface AssetLibraryDeps {
  copy: () => TownCopy
  notify: (msg: string) => void
}

export function createAssetLibrary(deps: AssetLibraryDeps) {
  const wardrobe = ref<TownWardrobeItem[]>([])
  const assetLibraryItems = ref<TownLibraryItem[]>([])
  const assetPacks = ref<TownAssetPackSummary[]>([])

  async function refreshAssetLibrary() {
    try {
      const res = await fetchAssetLibraryOnServer()
      if (res.ok) {
        assetLibraryItems.value = res.items || []
        assetPacks.value = res.packs || []
      }
    } catch {
      // Ignore offline
    }
  }

  async function uploadLibraryAsset(payload: {
    category: 'building' | 'prop' | 'terrain' | 'character'
    name: string
    file: Blob
    propKind?: string
  }) {
    try {
      const res = await addLibraryAssetOnServer(payload)
      if (res.ok) {
        await refreshAssetLibrary()
        townSound.sealContract()
        deps.notify(deps.copy().v4.libraryAddedToast)
      } else {
        deps.notify(deps.copy().v4.uploadFailedToast)
      }
      return res
    } catch {
      deps.notify(deps.copy().v4.uploadFailedToast)
      return { ok: false }
    }
  }

  async function removeLibraryAsset(itemId: string) {
    const res = await deleteLibraryAssetOnServer(itemId)
    if (res.ok) {
      await refreshAssetLibrary()
      townSound.click()
    }
    return res
  }

  async function importAssetPackFile(file: File) {
    try {
      const res = await importAssetPackOnServer(file)
      if (res.ok) {
        await refreshAssetLibrary()
        townSound.sealContract()
        deps.notify(deps.copy().v4.packImportedToast(res.pack?.name || file.name))
      } else {
        deps.notify(deps.copy().v4.packImportFailedToast)
      }
      return res
    } catch {
      deps.notify(deps.copy().v4.packImportFailedToast)
      return { ok: false }
    }
  }

  async function refreshWardrobe() {
    try {
      wardrobe.value = await fetchTownWardrobe()
    } catch {
      // Ignore offline
    }
  }

  return {
    wardrobe,
    assetLibraryItems,
    assetPacks,
    refreshAssetLibrary,
    uploadLibraryAsset,
    removeLibraryAsset,
    importAssetPackFile,
    refreshWardrobe,
  }
}
