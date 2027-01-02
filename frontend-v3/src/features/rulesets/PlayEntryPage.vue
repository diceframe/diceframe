<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowLeft } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage, getCurrentGameKey, peekApiCache } from '@/api/client'
import { activePeerGameClient } from '@/peer/game/bridge'
import { useAppLocale } from '@/lib/i18n'
import PlayPage from '@/pages/play/PlayPage.vue'
import ProfileBoardPanel from './ProfileBoardPanel.vue'
import GameplayProjectionPanel from './GameplayProjectionPanel.vue'
import { rulesetsApi, type ProfileView } from './api'

const TABLETOP_MODES = new Set(['', 'free', 'adventure', 'gal'])
const GalPlayPage = defineAsyncComponent(() => import('@/features/gal/GalPlayPage.vue'))

const route = useRoute()
const { t } = useAppLocale()
const key = computed(() => String(route.query.game || getCurrentGameKey() || ''))
const isPeerRoute = computed(() => route.query.peer === '1')
const deferToPeerPlayPage = computed(() => isPeerRoute.value && !activePeerGameClient())

const cachedDetail = key.value ? peekApiCache<Record<string, unknown>>(`/games/${encodeURIComponent(key.value)}`) : undefined
const cachedMode = cachedDetail ? String(cachedDetail.play_mode || '').trim().toLowerCase() : ''
const cachedUiView = cachedDetail ? String(cachedDetail.ui_view || '').trim().toLowerCase() : ''
const cachedIsTabletop = Boolean(cachedDetail && !cachedDetail.game_profile && TABLETOP_MODES.has(cachedMode))

const loading = ref(!cachedIsTabletop && !deferToPeerPlayPage.value && Boolean(key.value))
const resolved = ref(!key.value || cachedIsTabletop || deferToPeerPlayPage.value)
const loadErr = ref('')
const playMode = ref(cachedMode)
const uiView = ref(cachedUiView)
const profileState = ref<ProfileView | null>(null)
const providerView = ref<Record<string, unknown> | null>(null)
const providerDiagnostic = ref('')
let epoch = 0
let lastKey = ''

const isTabletop = computed(() => TABLETOP_MODES.has(playMode.value.trim().toLowerCase()))
const isGalView = computed(() => {
  if (profileState.value) return false
  const mode = playMode.value.trim().toLowerCase()
  const view = uiView.value.trim().toLowerCase()
  return view === 'gal' || mode === 'gal'
})

async function dispatchMode() {
  const cur = ++epoch
  const target = key.value
  loadErr.value = ''
  profileState.value = null
  providerView.value = null
  providerDiagnostic.value = ''
  if (!target || deferToPeerPlayPage.value) {
    playMode.value = ''
    uiView.value = ''
    loading.value = false
    resolved.value = true
    lastKey = target
    return
  }
  const hit = peekApiCache<Record<string, unknown>>(`/games/${encodeURIComponent(target)}`)
  const hitMode = hit ? String(hit.play_mode || '').trim().toLowerCase() : ''
  const hitUiView = hit ? String(hit.ui_view || '').trim().toLowerCase() : ''
  const hitTabletop = Boolean(hit && !hit.game_profile && TABLETOP_MODES.has(hitMode))
  if (hitTabletop) {
    playMode.value = hitMode
    uiView.value = hitUiView
    resolved.value = true
  } else {
    resolved.value = false
  }
  loading.value = true
  try {
    const detail = await gamesApi.detail(target) as unknown as Record<string, unknown>
    if (cur !== epoch) return
    const mode = String(detail.play_mode || '').trim().toLowerCase()
    playMode.value = mode
    uiView.value = String(detail.ui_view || '').trim().toLowerCase()
    if (detail.game_profile && TABLETOP_MODES.has(mode)) {
      const pv = await rulesetsApi.profileView(target)
      if (cur === epoch && pv?.profile) profileState.value = pv
    } else if (!TABLETOP_MODES.has(mode)) {
      try {
        const gv = await rulesetsApi.gameplayView(target)
        if (cur === epoch && gv?.ok) providerView.value = gv
        else if (cur === epoch) providerDiagnostic.value = String(gv?.diagnostic || gv?.code || '')
      } catch (e) {
        if (cur === epoch) providerDiagnostic.value = errorMessage(e)
      }
    }
    lastKey = target
    resolved.value = true
  } catch (e) {
    if (cur === epoch) {
      loadErr.value = errorMessage(e)
      resolved.value = false
    }
  } finally {
    if (cur === epoch) loading.value = false
  }
}

watch(key, (next) => {
  if (next !== lastKey || loadErr.value) void dispatchMode()
}, { immediate: true })
</script>

<template>
  <DfLoadingState :loading="loading" :loaded="resolved" :error="loadErr" variant="play" @retry="dispatchMode">
    <template #error-actions>
      <router-link to="/overview">
        <DfButton variant="outline" size="sm">
          <ArrowLeft class="h-3.5 w-3.5" />
          <span>{{ t('overview') }}</span>
        </DfButton>
      </router-link>
    </template>

    <ProfileBoardPanel v-if="profileState" :key="key" :game-key="key" :initial="profileState" />

    <GameplayProjectionPanel
      v-else-if="providerView || (!isTabletop && key)"
      :mode-id="playMode"
      :game-key="key"
      :projection="providerView"
      :diagnostic="providerDiagnostic"
      @refresh="dispatchMode"
    />

    <GalPlayPage v-else-if="isGalView" :key="key" />

    <PlayPage v-else />
  </DfLoadingState>
</template>
