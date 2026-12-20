import type { Ref } from 'vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

export function usePlaySeatOps(gameKey: Ref<string>, onRefresh: () => Promise<void>) {
  const { t } = useAppLocale()
  const toast = useToastStore()

  async function copySeatLink(userId: string) {
    if (!gameKey.value) return
    try {
      const res = await gamesApi.createSeatToken(gameKey.value, userId)
      const token = res.token || res.seat_token || ''
      const url = token
        ? `${window.location.origin}/#/join?game=${encodeURIComponent(gameKey.value)}&seat=${encodeURIComponent(token)}`
        : `${window.location.origin}/#/join?game=${encodeURIComponent(gameKey.value)}`
      if (await copyToClipboard(url)) toast.success(t('controlLinkCopied'))
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function setPlayerAway(userId: string, away: boolean) {
    if (!gameKey.value) return
    try {
      await gamesApi.setPlayerAway(gameKey.value, userId, away)
      await onRefresh()
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function setPlayerControl(userId: string, mode: 'ai' | 'human') {
    if (!gameKey.value) return
    try {
      await gamesApi.setPlayerControl(gameKey.value, userId, mode)
      toast.success(mode === 'ai' ? t('controlNowAi') : t('controlNowHuman'))
      await onRefresh()
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  async function kickPlayer(userId: string) {
    if (!gameKey.value) return
    const ok = await toast.confirm({
      title: t('kickPlayerTitle'),
      content: t('kickPlayerContent', { name: userId }),
      confirmText: t('kick'),
      danger: true,
    })
    if (!ok) return
    try {
      await gamesApi.removePlayer(gameKey.value, userId)
      toast.success(t('kicked'))
      await onRefresh()
    } catch (err) {
      toast.error(errorMessage(err))
    }
  }

  return {
    copySeatLink,
    setPlayerAway,
    setPlayerControl,
    kickPlayer,
  }
}
