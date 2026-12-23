import { createRouter, createWebHashHistory, type RouteLocationNormalized, type RouteRecordRaw } from 'vue-router'
import { checkOwnerAccess, getSeatToken, getRoomToken } from '@/api/client'
import { activePeerGameClient } from '@/peer/game/bridge'

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: '/overview' },
  { path: '/login', name: 'login', meta: { public: true, noShell: true }, component: () => import('@/pages/auth/LoginPage.vue') },
  { path: '/join', name: 'join', meta: { public: true, noShell: true }, component: () => import('@/pages/player/JoinPage.vue') },
  { path: '/peer', name: 'peer', meta: { public: true, noShell: true }, component: () => import('@/pages/player/PeerConnectPage.vue') },
  { path: '/overview', name: 'overview', component: () => import('@/pages/overview/OverviewPage.vue') },
  { path: '/create', name: 'create', component: () => import('@/pages/create/CreatePage.vue') },
  { path: '/play', name: 'play', component: () => import('@/features/rulesets/PlayEntryPage.vue') },
  { path: '/settings', name: 'settings', component: () => import('@/pages/settings/SettingsPage.vue') },
  { path: '/plugins', name: 'plugins', component: () => import('@/pages/plugins/PluginsPage.vue') },
  { path: '/characters', name: 'characters', component: () => import('@/pages/characters/CharactersPage.vue') },
  { path: '/lorebook', name: 'lorebook', component: () => import('@/pages/lorebook/LorebookPage.vue') },
  { path: '/library', name: 'library', props: { mode: 'library' }, component: () => import('@/pages/workspace/ContentPages.vue') },
  { path: '/worlds', name: 'worlds', props: { mode: 'worlds' }, component: () => import('@/pages/workspace/ContentPages.vue') },
  { path: '/town', name: 'town-lobby', meta: { noShell: true }, component: () => import('@/features/town/TownLobbyView.vue') },
  { path: '/town/play/:worldId', name: 'town-play', meta: { noShell: true }, component: () => import('@/features/town/TownPlayView.vue') },
  { path: '/rules', name: 'rules', props: { mode: 'rules' }, component: () => import('@/pages/workspace/ContentPages.vue') },
  { path: '/adventures', name: 'adventures', props: { mode: 'adventures' }, component: () => import('@/pages/workspace/ContentPages.vue') },
  { path: '/modules', name: 'modules', component: () => import('@/features/modules/ModulesStorePage.vue') },
  { path: '/modules/import', name: 'module-import-guide', component: () => import('@/features/modules/ImporterGuidePage.vue') },
  { path: '/modules/:moduleId', name: 'module-detail', component: () => import('@/pages/workspace/ModuleDetailPage.vue') },
  { path: '/creator', name: 'creator', component: () => import('@/pages/workspace/CreatorPage.vue') },
  { path: '/creator/studio/:projectId', name: 'creator-studio', component: () => import('@/pages/workspace/CreatorStudioPage.vue') },
  { path: '/memory', name: 'memory', props: { mode: 'memory' }, component: () => import('@/pages/workspace/UtilityPages.vue') },
  { path: '/logs', name: 'logs', props: { mode: 'logs' }, component: () => import('@/pages/workspace/UtilityPages.vue') },
  { path: '/legal/terms', name: 'legal-terms', meta: { public: true, noShell: true }, props: { mode: 'legal', document: 'terms' }, component: () => import('@/pages/workspace/UtilityPages.vue') },
  { path: '/legal/privacy', name: 'legal-privacy', meta: { public: true, noShell: true }, props: { mode: 'legal', document: 'privacy' }, component: () => import('@/pages/workspace/UtilityPages.vue') },
  { path: '/map', name: 'map', component: () => import('@/pages/play/MapPage.vue') },
  { path: '/tactical-scene', name: 'tactical-scene', component: () => import('@/features/tactical-scene/TacticalSceneEditorPage.vue') },
  { path: '/dnd5e-import', name: 'dnd5e-import', component: () => import('@/features/dnd5e-import/Dnd5eImportPage.vue') },
  { path: '/:pathMatch(.*)*', redirect: '/overview' },
]

export const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

const prefetchedRouteNames = new Set<string>()

/** Warm lazy route chunks on hover/focus so sidebar navigation switches feel instantaneous. */
export function prefetchRouteByName(name: string): void {
  if (!name || prefetchedRouteNames.has(name)) return
  const matched = routes.find(r => r.name === name)
  if (!matched || typeof matched.component !== 'function') return
  prefetchedRouteNames.add(name)
  void Promise.resolve((matched.component as () => Promise<unknown>)()).catch(() => {
    prefetchedRouteNames.delete(name)
  })
}

export function isGuestPlayRoute(to: Pick<RouteLocationNormalized, 'name' | 'query'>): boolean {
  if (to.name !== 'play' && to.name !== 'map') return false
  if (to.query.share || to.query.user) return true
  if (to.query.peer === '1' || activePeerGameClient()) return true
  return false
}

export function isPublicRoute(to: Pick<RouteLocationNormalized, 'name' | 'query' | 'meta'>): boolean {
  if (to.meta?.public) return true
  if (isGuestPlayRoute(to)) return true
  if (to.name === 'play' || to.name === 'map') {
    const gameKey = String(to.query.game || '')
    if (gameKey && (getSeatToken(gameKey) || getRoomToken(gameKey))) return true
  }
  if (to.name === 'town-play' && Boolean(to.query.share)) return true
  return false
}

router.beforeEach(async (to) => {
  if (isPublicRoute(to)) return true
  const status = await checkOwnerAccess()
  if (status === 'login-required') {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  return true
})

if (typeof window !== 'undefined') {
  window.addEventListener('df:auth-expired', () => {
    const current = router.currentRoute.value
    if (!isPublicRoute(current) && current.name !== 'login') {
      void router.replace({ name: 'login', query: { redirect: current.fullPath } })
    }
  })
}
