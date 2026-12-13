import { nextTick } from 'vue'
import {
  createRouter,
  createWebHashHistory,
  type LocationQuery,
  type RouteLocationNormalized,
  type RouteRecordName,
  type RouteRecordRaw,
} from 'vue-router'
import { checkOwnerAccess, type OwnerAccessStatus } from '@/api/client'

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: { name: 'overview' } },
  { path: '/login', name: 'login', component: () => import('@/features/auth/LoginView.vue') },
  { path: '/overview', name: 'overview', component: () => import('@/features/overview/OverviewView.vue') },
  { path: '/create', name: 'create', component: () => import('@/features/create/CreateView.vue') },
  { path: '/play', name: 'play', component: () => import('@/features/game-profiles/PlayEntry.vue') },
  { path: '/join', name: 'join', component: () => import('@/features/player/JoinView.vue') },
  { path: '/peer', name: 'peer', component: () => import('@/features/peer/PeerConnectView.vue') },
  { path: '/characters', name: 'characters', component: () => import('@/features/admin/CharactersView.vue') },
  { path: '/library', name: 'library', component: () => import('@/features/library/ContentLibraryView.vue') },
  { path: '/creator', name: 'creator', component: () => import('@/features/creator/CreatorView.vue') },
  { path: '/creator/studio/:projectId', name: 'creator-studio', component: () => import('@/features/creator/CreatorStudioView.vue') },
  { path: '/map', name: 'map', component: () => import('@/features/maps/MapView.vue') },
  { path: '/tactical-scene', name: 'tactical-scene', component: () => import('@/features/tactical-scene/TacticalSceneView.vue') },
  { path: '/dnd5e-import', name: 'dnd5e-import', component: () => import('@/features/dnd5e-import/Dnd5eImportView.vue') },
  { path: '/lorebook', name: 'lorebook', component: () => import('@/features/lorebook/LorebookView.vue') },
  { path: '/worlds', name: 'worlds', component: () => import('@/features/worlds/WorldsView.vue') },
  { path: '/town', name: 'town-lobby', component: () => import('@/features/town/TownLobbyView.vue') },
  { path: '/town/play/:worldId', name: 'town-play', component: () => import('@/features/town/TownPlayView.vue') },
  { path: '/adventures', name: 'adventures', component: () => import('@/features/admin/AdventuresView.vue') },
  { path: '/modules', name: 'modules', component: () => import('@/features/modules/ModulesView.vue') },
  { path: '/modules/:moduleId', name: 'module-detail', component: () => import('@/features/modules/ModuleDetailView.vue') },
  { path: '/memory', name: 'memory', component: () => import('@/features/admin/MemoryView.vue') },
  { path: '/logs', name: 'logs', component: () => import('@/features/admin/LogsView.vue') },
  // W2：/rules 路径与名称保留（深链不破坏），页面升级为「规则与玩法」看板，
  // 旧模板编辑器整组件内嵌为第二个页签。
  { path: '/rules', name: 'rules', component: () => import('@/features/rules/RulesGameplayView.vue') },
  { path: '/settings', name: 'settings', component: () => import('@/features/admin/SettingsView.vue') },
  { path: '/plugins', name: 'plugins', component: () => import('@/features/plugins/PluginsView.vue') },
  {
    path: '/legal/terms',
    name: 'legal-terms',
    component: () => import('@/features/legal/LegalView.vue'),
    props: { document: 'terms' },
  },
  {
    path: '/legal/privacy',
    name: 'legal-privacy',
    component: () => import('@/features/legal/LegalView.vue'),
    props: { document: 'privacy' },
  },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

type PublicRoute = {
  name: RouteRecordName | null | undefined
  query: LocationQuery
}

export function isPublicRoute(route: PublicRoute): boolean {
  if (route.name === 'login' || route.name === 'join' || route.name === 'peer' || String(route.name || '').startsWith('legal-')) return true
  if (route.name === 'town-play' && Boolean(route.query.share)) return true
  return route.name === 'play' && Boolean(route.query.user || route.query.share)
}

export async function requireOwnerAccess(
  to: RouteLocationNormalized,
  probe: () => Promise<OwnerAccessStatus> = checkOwnerAccess,
) {
  if (isPublicRoute(to)) return true
  const status = await probe()
  if (status !== 'login-required') return true
  return {
    name: 'login',
    query: { redirect: `${location.pathname}#${to.fullPath}` },
  }
}

router.beforeEach((to) => requireOwnerAccess(to))

let finishViewTransition: (() => void) | null = null
let viewTransitionTimer: ReturnType<typeof setTimeout> | null = null

function settleViewTransition() {
  if (viewTransitionTimer) {
    clearTimeout(viewTransitionTimer)
    viewTransitionTimer = null
  }
  const done = finishViewTransition
  finishViewTransition = null
  done?.()
}

router.beforeResolve((to, from) => {
  settleViewTransition()
  if (to.name === from.name || !from.name) return
  if (typeof document === 'undefined' || typeof window === 'undefined') return
  const doc = document as Document & { startViewTransition?: (cb: () => Promise<void> | void) => unknown }
  if (typeof doc.startViewTransition !== 'function') return
  if (document.documentElement.dataset.effects === 'low') return
  if (typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return

  return new Promise<void>((resolveNavigation) => {
    doc.startViewTransition?.(
      () => new Promise<void>((resolvePaint) => {
        finishViewTransition = resolvePaint
        viewTransitionTimer = setTimeout(settleViewTransition, 350)
        resolveNavigation()
      }),
    )
  })
})

router.afterEach(() => {
  if (!finishViewTransition) return
  void nextTick(settleViewTransition)
})

router.onError(settleViewTransition)

export default router
