import { computed, ref, type Ref } from 'vue'
import type { HubDetailPayload } from './PluginHubDetailModal.vue'
import { pluginsApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { MarketplaceItem, PluginInfo } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import type { PluginUpdateInfo } from './pluginCatalog'

export function usePluginHubDetail(options: {
  installed: Ref<PluginInfo[]>
  pluginUpdates: Ref<Record<string, PluginUpdateInfo>>
  busyId: Ref<string>
  pluginBusy: (id: string) => boolean
}) {
  const { t } = useAppLocale()
  const toast = useToastStore()

  const hubDetailModal = ref<HubDetailPayload | null>(null)
  const hubDetailLoading = ref(false)
  const hubDetailBusy = computed(() => Boolean(hubDetailModal.value && options.pluginBusy(String(hubDetailModal.value.id || ''))))
  let requestSeq = 0

  function closeHubDetail() {
    requestSeq += 1
    hubDetailModal.value = null
    hubDetailLoading.value = false
  }

  async function openHubDetail(item: MarketplaceItem) {
    const seq = ++requestSeq
    const updateInfo = options.pluginUpdates.value[item.id]
    hubDetailModal.value = {
      ...(item as unknown as HubDetailPayload),
      installed: Boolean(updateInfo?.isInstalled ?? item.installed),
      latest_version: updateInfo?.latestVersion || item.version,
      has_update: Boolean(updateInfo?.hasUpdate),
      installed_version: updateInfo?.installedVersion || item.installed_version,
      needs_core_update: Boolean(updateInfo?.needsCoreUpdate),
      min_app_version: updateInfo?.minAppVersion,
      verification_error: updateInfo?.verificationError,
    }
    hubDetailLoading.value = true
    try {
      const [detail, readme, ratings] = await Promise.allSettled([
        pluginsApi.hubDetail(item.id),
        pluginsApi.hubReadme(item.id),
        pluginsApi.hubRatings(item.id),
      ])
      if (seq !== requestSeq || hubDetailModal.value?.id !== item.id) return
      const detailData = detail.status === 'fulfilled' ? { ...detail.value } : {}
      // Hub detail returns `readme` as a metadata object ({ available, status, ... }); never let it overwrite markdown text.
      if (detailData.readme && typeof detailData.readme !== 'string') delete detailData.readme
      const readmeVal = readme.status === 'fulfilled' ? readme.value : null
      const readmeText = typeof readmeVal?.markdown === 'string' && readmeVal.markdown.trim()
        ? readmeVal.markdown
        : typeof readmeVal?.readme === 'string' && readmeVal.readme.trim()
          ? readmeVal.readme
          : typeof readmeVal?.content === 'string' && readmeVal.content.trim()
            ? readmeVal.content
            : ''
      const ratingsData = ratings.status === 'fulfilled' ? ratings.value : {}
      const ownRatingRaw = (ratingsData.own_rating as Record<string, unknown> | undefined)?.stars ?? ratingsData.user_rating ?? detailData.own_rating ?? null
      const liveUpdate = options.pluginUpdates.value[item.id]
      hubDetailModal.value = {
        ...(item as unknown as HubDetailPayload),
        ...(detailData as Partial<HubDetailPayload>),
        installed: Boolean(liveUpdate?.isInstalled ?? item.installed ?? options.installed.value.some(p => p.id === item.id)),
        latest_version: liveUpdate?.latestVersion || item.version,
        installed_version: liveUpdate?.installedVersion || item.installed_version,
        has_update: Boolean(liveUpdate?.hasUpdate),
        needs_core_update: Boolean(liveUpdate?.needsCoreUpdate),
        min_app_version: liveUpdate?.minAppVersion,
        verification_error: liveUpdate?.verificationError,
        readme: readmeText || (typeof item.description === 'string' ? item.description : ''),
        own_rating: ownRatingRaw === null || ownRatingRaw === undefined ? null : Number(ownRatingRaw),
        rating_summary: (ratingsData.summary || ratingsData.rating_summary || detailData.rating_summary) as HubDetailPayload['rating_summary'],
      }
    } finally {
      if (seq === requestSeq) hubDetailLoading.value = false
    }
  }

  async function rateHubItem(id: string, rating: number | null) {
    options.busyId.value = `rate:${id}`
    try {
      if (rating === null) {
        await pluginsApi.deletePluginRating(id)
        if (hubDetailModal.value?.id === id) hubDetailModal.value = { ...hubDetailModal.value, own_rating: null }
        toast.success(t('hubClearRating'))
      } else {
        const res = await pluginsApi.ratePlugin(id, rating)
        if (hubDetailModal.value?.id === id) {
          hubDetailModal.value = {
            ...hubDetailModal.value,
            own_rating: rating,
            ...(res.summary ? { rating_summary: res.summary as HubDetailPayload['rating_summary'] } : {}),
          }
        }
        toast.success(`★ ${rating}`)
      }
    } catch (err) { toast.error(errorMessage(err)) } finally { options.busyId.value = '' }
  }

  async function likeHubItem(id: string, nextLiked: boolean) {
    options.busyId.value = `like:${id}`
    try {
      const res = await pluginsApi.likePlugin(id, nextLiked)
      if (hubDetailModal.value?.id === id) {
        hubDetailModal.value = {
          ...hubDetailModal.value,
          liked: res.liked ?? nextLiked,
          stats: {
            ...(hubDetailModal.value.stats || {}),
            likes: res.likes_count ?? Math.max(0, (hubDetailModal.value.stats?.likes || 0) + (nextLiked ? 1 : -1)),
          },
        }
      }
      toast.success(nextLiked ? t('likedSuccess') : t('hubUnlike'))
    } catch (err) { toast.error(errorMessage(err)) } finally { options.busyId.value = '' }
  }

  return {
    hubDetailModal,
    hubDetailLoading,
    hubDetailBusy,
    openHubDetail,
    closeHubDetail,
    rateHubItem,
    likeHubItem,
  }
}
