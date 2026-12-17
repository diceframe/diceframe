<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowLeft, RefreshCw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage, getCurrentGameKey } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import PlayPage from '@/pages/play/PlayPage.vue'
import ProfileBoardPanel from './ProfileBoardPanel.vue'
import GameplayProjectionPanel from './GameplayProjectionPanel.vue'
import { rulesetsApi, type ProfileView } from './api'

const TABLETOP_MODES = new Set(['', 'free', 'adventure', 'gal'])

const route = useRoute()
const { t } = useAppLocale()
const key = computed(() => String(route.query.game || getCurrentGameKey() || ''))

const loading = ref(false)
const loadErr = ref('')
const playMode = ref('')
const profileState = ref<ProfileView | null>(null)
const providerView = ref<Record<string, unknown> | null>(null)
const providerDiagnostic = ref('')
let epoch = 0
let lastKey = ''

const isTabletop = computed(() => TABLETOP_MODES.has(playMode.value.trim().toLowerCase()))

async function dispatchMode() {
  const cur = ++epoch
  const target = key.value
  loadErr.value = ''
  profileState.value = null
  providerView.value = null
  providerDiagnostic.value = ''
  if (!target) {
    playMode.value = ''
    loading.value = false
    return
  }
  loading.value = true
  try {
    const detail = await gamesApi.detail(target) as unknown as Record<string, unknown>
    if (cur !== epoch) return
    const mode = String(detail.play_mode || '').trim().toLowerCase()
    playMode.value = mode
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
  } catch (e) {
    if (cur === epoch) loadErr.value = errorMessage(e)
  } finally {
    if (cur === epoch) loading.value = false
  }
}

watch(key, (next) => {
  if (next !== lastKey || loadErr.value) void dispatchMode()
}, { immediate: true })
</script>

<template>
  <div v-if="loading && !profileState && !providerView && !isTabletop" class="h-full grid place-items-center text-sm text-[var(--text-muted)]">
    {{ t('loading') }}
  </div>

  <div v-else-if="loadErr" class="h-full grid place-items-center p-6">
    <div class="rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface-1)] p-8 max-w-md w-full text-center space-y-4">
      <p class="text-sm text-[var(--danger)]">{{ loadErr }}</p>
      <div class="flex items-center justify-center gap-2.5">
        <DfButton variant="primary" size="sm" @click="dispatchMode">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('refresh') }}</span>
        </DfButton>
        <router-link to="/overview">
          <DfButton variant="outline" size="sm">
            <ArrowLeft class="h-3.5 w-3.5" />
            <span>{{ t('overview') }}</span>
          </DfButton>
        </router-link>
      </div>
    </div>
  </div>

  <ProfileBoardPanel v-else-if="profileState" :key="key" :game-key="key" :initial="profileState" />

  <GameplayProjectionPanel
    v-else-if="providerView || (!isTabletop && key)"
    :mode-id="playMode"
    :game-key="key"
    :projection="providerView"
    :diagnostic="providerDiagnostic"
    @refresh="dispatchMode"
  />

  <PlayPage v-else />
</template>
