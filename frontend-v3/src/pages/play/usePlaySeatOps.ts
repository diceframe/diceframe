import type { Ref } from 'vue'
import { gamesApi } from '@/api/endpoints'
import { ApiError, errorMessage } from '@/api/client'
import { copyToClipboard } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const seatTokenCache = new Map<string, string>()

export function usePlaySeatOps(gameKey: Ref<string>, onRefresh: () => Promise<void>) {
  const { t } = useAppLocale()
  const toast = useToastStore()

  function buildJoinUrl(key: string, token: string): string {
    return token
      ? `${window.location.origin}/#/join?game=${encodeURIComponent(key)}&seat=${encodeURIComponent(token)}`
      : `${window.location.origin}/#/join?game=${encodeURIComponent(key)}`
  }

  async function copySeatLink(userId: string) {
    const key = gameKey.value
    if (!key) return
    const cacheKey = `${key}\u0000${userId}`
    const cached = seatTokenCache.get(cacheKey) || ''
    try {
      const res = await gamesApi.createSeatToken(key, userId, { check: cached || undefined })
      const token = String(res.token || res.seat_token || '')
      if (token) seatTokenCache.set(cacheKey, token)
      if (await copyToClipboard(buildJoinUrl(key, token))) toast.success(t('controlLinkCopied'))
      else toast.error(t('copyFailed'))
    } catch (err) {
      if (err instanceof ApiError && err.code === 'SEAT_TOKEN_EXISTS') {
        seatTokenCache.delete(cacheKey)
        const ok = await toast.confirm({
          title: t('seatRotateConfirmTitle'),
          content: t('seatRotateConfirmBody'),
          confirmText: t('seatRotateConfirmAction'),
          danger: true,
        })
        if (!ok) return
        try {
          const rotated = await gamesApi.createSeatToken(key, userId, { rotate: true })
          const nextToken = String(rotated.token || rotated.seat_token || '')
          if (nextToken) seatTokenCache.set(cacheKey, nextToken)
          if (await copyToClipboard(buildJoinUrl(key, nextToken))) toast.success(t('controlLinkCopied'))
          else toast.error(t('copyFailed'))
        } catch (rotateErr) {
          toast.error(errorMessage(rotateErr))
        }
        return
      }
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
