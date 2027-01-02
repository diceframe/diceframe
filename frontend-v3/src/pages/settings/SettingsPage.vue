<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft,
  ArrowLeftRight,
  Check,
  Cloud,
  Info,
  Palette,
  Plug,
  RotateCcw,
  Search,
  Server,
  Share2,
  ShieldCheck,
  Sparkles,
  Trophy,
  Users,
  Volume2,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import ProvidersPane from './ProvidersPane.vue'
import ModelsPane from './ModelsPane.vue'
import ExternalAiPane from './ExternalAiPane.vue'
import ExperiencePanes from './ExperiencePanes.vue'
import InfraPanes from './InfraPanes.vue'
import { usePageRefresh, useUnsavedGuard } from '@/composables'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useUpdateStore } from '@/stores/useUpdateStore'
import type { SettingsPaneHandle } from './settingsDirty'

type SectionId = 'api' | 'models' | 'external_ai' | 'game' | 'general' | 'appearance' | 'network' | 'sharing' | 'handoff' | 'security' | 'honors' | 'about'

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const showEyebrow = computed(() => locale.value === 'zh-CN' || locale.value === 'ja')
const store = useSettingsStore()
const updateStore = useUpdateStore()

const activeSection = ref<SectionId>('api')
const activePaneRef = ref<SettingsPaneHandle | null>(null)
const mobileTabsRef = ref<HTMLElement | null>(null)
const search = ref('')

const hasUnsavedChanges = computed(() => Boolean(activePaneRef.value?.isDirty))
const savingActivePane = computed(() => Boolean(activePaneRef.value?.saving))

function discardActivePane() {
  activePaneRef.value?.discard()
}

const unsavedGuard = useUnsavedGuard({
  isDirty: hasUnsavedChanges,
  discard: discardActivePane,
  title: () => t('unsavedLeaveTitle'),
  content: () => t('settingsUnsavedLeaveDesc'),
  discardText: () => t('settingsDiscardAndLeave'),
  cancelText: () => t('settingsKeepEditing'),
  routeUpdate: (to, from) => to.query.section !== from.query.section,
})

const categories = computed(() => [
  {
    id: 'ai',
    label: t('settingsGroupAi'),
    items: [
      { id: 'api' as SectionId, label: t('settingsSectionApi'), desc: t('aiProvidersHint'), icon: Server },
      { id: 'models' as SectionId, label: t('settingsSectionModels'), desc: t('modelRoutingHint'), icon: Sparkles },
      { id: 'external_ai' as SectionId, label: t('settingsSectionExternalAi'), desc: t('settingsSectionExternalAiDesc'), icon: Plug },
    ],
  },
  {
    id: 'exp',
    label: t('settingsSectionGeneral'),
    items: [
      { id: 'game' as SectionId, label: t('settingsNavPlayAssistant'), desc: t('assistantAgentTokensHint'), icon: Users },
      { id: 'general' as SectionId, label: t('settingsNavVoice'), desc: t('ttsSettingsHint'), icon: Volume2 },
      { id: 'appearance' as SectionId, label: t('settingsGroupAppearance'), desc: t('settingsGroupAppearanceDesc'), icon: Palette },
    ],
  },
  {
    id: 'net',
    label: t('settingsGroupNetwork'),
    items: [
      { id: 'network' as SectionId, label: t('settingsNavNetworkMirrors'), desc: t('proxyHint'), icon: Cloud },
      { id: 'sharing' as SectionId, label: t('settingsGroupConnect'), desc: t('settingsGroupConnectDesc'), icon: Share2 },
      { id: 'handoff' as SectionId, label: t('settingsNavHandoff'), desc: t('settingsNavHandoffDesc'), icon: ArrowLeftRight },
      { id: 'security' as SectionId, label: t('settingsGroupSecurity'), desc: t('settingsGroupSecurityDesc'), icon: ShieldCheck },
    ],
  },
  {
    id: 'sys',
    label: t('appNavGroupSystem'),
    items: [
      { id: 'honors' as SectionId, label: t('settingsSectionHonors'), desc: t('honorsCabinetSubtitle'), icon: Trophy },
      { id: 'about' as SectionId, label: t('settingsGroupAbout'), desc: t('settingsGroupAboutDesc'), icon: Info },
    ],
  },
])

const allItems = computed(() => categories.value.flatMap(c => c.items))
const currentItem = computed(() => allItems.value.find(i => i.id === activeSection.value) || allItems.value[0])

const SEARCH_INDEX: Array<{ section: SectionId; keywords: string }> = [
  { section: 'api', keywords: 'provider api key base url openai anthropic deepseek ollama gemini 模型 服务商 密钥' },
  { section: 'models', keywords: 'model fallback reasoning effort check embedding vector imagegen tts asr temperature top_p tokens 推理 备用 向量 检定 生图 预算' },
  { section: 'external_ai', keywords: 'mcp cli skill token claude cursor codex cherry external agent 外部 令牌 接入 技能' },
  { section: 'game', keywords: 'game defaults narrative perspective story mode push dice reveal assistant agent tokens floating launcher reset position 默认 视角 助手 推骰 悬浮球 重置 位置 图标' },
  { section: 'general', keywords: 'voice tts speed rate auto speak asr microphone 音色 朗读 语速 语音 录音' },
  { section: 'appearance', keywords: 'theme dark light skin color background wallpaper login language ornaments effects 外观 皮肤 壁纸 登录 语言 纹样 动效' },
  { section: 'network', keywords: 'proxy mirror speed github 代理 镜像 测速 网络' },
  { section: 'sharing', keywords: 'public url cors bot token tunnel 公开地址 跨域 机器人 穿透 隧道' },
  { section: 'handoff', keywords: 'handoff sync transfer peer lan webdav export import backup mobile 跨端 接力 同步 局域网 网盘 导出 导入 备份 手机' },
  { section: 'security', keywords: 'password login history device pairing qr revoke 密码 登录 历史 配对 设备 吊销 安全' },
  { section: 'honors', keywords: 'honor badge plaque trophy 荣誉 徽章 铭牌 激活' },
  { section: 'about', keywords: 'about update channel rollback restart runtime logs timeout github afdian cover cache thumbnail 关于 更新 回滚 重启 日志 超时 封面 缩略图 缓存' },
]

const filteredCategories = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return categories.value
  const matchedSections = new Set(
    SEARCH_INDEX.filter(entry => entry.keywords.toLowerCase().includes(q)).map(entry => entry.section),
  )
  if (t('coverCacheTitle').toLowerCase().includes(q) || t('coverClear').toLowerCase().includes(q)) matchedSections.add('about')
  return categories.value
    .map(cat => ({
      ...cat,
      items: cat.items.filter(i => matchedSections.has(i.id) || `${i.label} ${i.desc}`.toLowerCase().includes(q)),
    }))
    .filter(cat => cat.items.length > 0)
})

async function selectSection(id: SectionId) {
  if (id === activeSection.value) return
  if (!(await unsavedGuard.confirmLeave({ reason: 'custom' }))) return
  activeSection.value = id
  void router.replace({ query: { ...route.query, section: id } })
}

async function refreshSettings() {
  if (!(await unsavedGuard.confirmLeave({ reason: 'custom' }))) return
  await store.load()
}

async function saveActivePane() {
  await activePaneRef.value?.save()
}

function exitSettings() {
  if (typeof window !== 'undefined' && window.history.state?.back) {
    router.back()
    return
  }
  void router.push('/overview')
}

watch(() => route.query.section, (val) => {
  const s = String(val || '') as SectionId
  if (allItems.value.some(i => i.id === s)) activeSection.value = s
}, { immediate: true })

watch(activeSection, async (id) => {
  await nextTick()
  mobileTabsRef.value?.querySelector<HTMLElement>(`[data-section-tab="${id}"]`)?.scrollIntoView?.({ inline: 'center', block: 'nearest' })
})

onMounted(() => {
  if (!store.loaded) void store.load()
})
usePageRefresh(refreshSettings)
</script>

<template>
  <DfPageShell hide-header full-bleed class="h-full min-h-0 flex-1 flex flex-col !py-0 !space-y-0">
    <div class="h-full min-h-0 flex-1 flex flex-col md:flex-row overflow-hidden" data-testid="settings-workspace">
    <!-- Mobile Compact Horizontal Settings Switcher -->
    <div class="md:hidden shrink-0 border-b border-[var(--border-subtle)] bg-[var(--glass-bg)] backdrop-blur-md px-4 py-3 space-y-2.5">
      <div class="relative">
        <Search class="h-4 w-4 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
        <input
          v-model="search"
          type="text"
          :placeholder="t('searchSettingsPlaceholder')"
          class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-9 pr-3 text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--accent-border)]"
        />
      </div>
      <div ref="mobileTabsRef" class="flex items-center gap-1.5 overflow-x-auto df-no-scrollbar pb-0.5">
        <button
          v-for="item in filteredCategories.flatMap(c => c.items)"
          :key="item.id"
          :data-section-tab="item.id"
          type="button"
          class="h-8 px-3 rounded-xl inline-flex items-center gap-1.5 text-xs whitespace-nowrap shrink-0 border transition-colors cursor-pointer"
          :class="activeSection === item.id
            ? 'bg-[var(--accent-soft)] border-[var(--accent-border)] text-[var(--accent-strong)] font-semibold'
            : 'bg-[var(--bg-surface-2)] border-[var(--border-subtle)] text-[var(--text-secondary)]'"
          @click="selectSection(item.id)"
        >
          <component :is="item.icon" class="h-3.5 w-3.5 shrink-0" />
          <span>{{ item.label }}</span>
          <span v-if="activeSection === item.id && hasUnsavedChanges" class="h-1.5 w-1.5 rounded-full bg-[var(--accent)] shrink-0" />
          <span v-else-if="item.id === 'about' && updateStore.hasAnyUpdate" class="h-2 w-2 rounded-full bg-[var(--danger)] shrink-0" />
        </button>
      </div>
    </div>

    <!-- Desktop Dedicated Full-Height Settings Sidebar (Replaces Global App Sidebar) -->
    <aside class="hidden md:flex flex-col w-[258px] shrink-0 border-r border-[var(--border-subtle)] bg-[var(--glass-bg-strong)] backdrop-blur-xl select-none" data-testid="settings-sidebar">
      <div class="px-3.5 pt-3.5 pb-3 border-b border-[var(--border-subtle)] space-y-2.5">
        <DfButton
          variant="ghost"
          size="sm"
          class="w-full justify-start"
          data-testid="settings-back-btn"
          @click="exitSettings"
        >
          <ArrowLeft class="h-4 w-4 shrink-0" />
          <span class="truncate">{{ t('settingsBackToApp') }}</span>
        </DfButton>
        <div class="relative">
          <Search class="h-4 w-4 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            v-model="search"
            type="text"
            :placeholder="t('searchSettingsPlaceholder')"
            class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-9 pr-3 text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--accent-border)]"
          />
        </div>
      </div>

      <nav class="flex-1 overflow-y-auto px-3 py-4 space-y-5">
        <div v-for="cat in filteredCategories" :key="cat.id" class="space-y-1">
          <p class="px-3 pb-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-[var(--text-muted)]">{{ cat.label }}</p>
          <button
            v-for="item in cat.items"
            :key="item.id"
            type="button"
            class="w-full h-9 px-3 rounded-xl flex items-center gap-2.5 text-left text-[14px] transition-colors cursor-pointer border"
            :class="activeSection === item.id
              ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold border-[var(--accent-border)]/70 shadow-[inset_0_1px_0_var(--inset-highlight)]'
              : 'border-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]'"
            @click="selectSection(item.id)"
          >
            <component :is="item.icon" class="h-4 w-4 shrink-0" />
            <span class="truncate">{{ item.label }}</span>
            <span
              v-if="activeSection === item.id && hasUnsavedChanges"
              class="ml-auto h-2 w-2 rounded-full bg-[var(--accent)] shrink-0"
              :title="t('modelRoutingUnsaved')"
            />
            <span v-else-if="item.id === 'about' && updateStore.hasAnyUpdate" class="ml-auto h-2 w-2 rounded-full bg-[var(--danger)] shrink-0" />
          </button>
        </div>
      </nav>
    </aside>

    <!-- Spacious Independently-Scrollable Right Content Workspace -->
    <div class="flex-1 min-w-0 min-h-0 overflow-y-auto md:[scrollbar-gutter:stable]">
      <div class="mx-auto w-full max-w-[1040px] px-4 sm:px-8 lg:px-10 py-6 md:py-8 pb-24 md:pb-12 space-y-6">
        <header class="space-y-4">
          <div class="flex flex-wrap items-end justify-between gap-4">
            <div class="min-w-0">
              <p v-if="showEyebrow" class="df-eyebrow">SYSTEM SETTINGS</p>
              <h1 class="df-display df-illuminated-text text-[26px] md:text-[32px] font-bold mt-0.5">{{ currentItem.label }}</h1>
              <p v-if="currentItem.desc" class="text-[13.5px] text-[var(--text-muted)] mt-1">{{ currentItem.desc }}</p>
            </div>
          </div>
          <div class="df-ornate-divider" />
        </header>

        <DfLoadingState :loading="store.loading" :loaded="store.loaded" :error="store.error" variant="form" :count="4" @retry="refreshSettings">
          <ProvidersPane v-if="activeSection === 'api'" ref="activePaneRef" />
          <ModelsPane v-else-if="activeSection === 'models'" ref="activePaneRef" />
          <ExternalAiPane v-else-if="activeSection === 'external_ai'" ref="activePaneRef" />
          <ExperiencePanes
            v-else-if="activeSection === 'game' || activeSection === 'general' || activeSection === 'appearance'"
            ref="activePaneRef"
            :section="activeSection"
          />
          <InfraPanes v-else ref="activePaneRef" :section="activeSection" />
        </DfLoadingState>

        <!-- Floating Sticky Unsaved Changes Bar -->
        <Transition
          enter-active-class="transition duration-150 ease-out"
          enter-from-class="translate-y-2 opacity-0"
          enter-to-class="translate-y-0 opacity-100"
          leave-active-class="transition duration-100 ease-in"
          leave-from-class="translate-y-0 opacity-100"
          leave-to-class="translate-y-2 opacity-0"
        >
          <div
            v-if="hasUnsavedChanges"
            role="status"
            class="sticky bottom-0 md:bottom-4 z-20 -mx-4 md:mx-0 rounded-t-2xl md:rounded-2xl df-glass-panel border border-[var(--accent-border)] bg-[var(--bg-surface-1)]/95 px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] md:py-3 shadow-lg flex flex-wrap items-center justify-between gap-3"
          >
            <div class="flex items-center gap-2.5 min-w-0">
              <span class="h-2.5 w-2.5 rounded-full bg-[var(--accent)] shrink-0 animate-pulse" />
              <span class="text-xs sm:text-[13px] font-medium text-[var(--text-primary)] truncate">
                {{ t('settingsUnsavedBannerHint') }}
              </span>
            </div>
            <div class="flex items-center gap-2 shrink-0">
              <DfButton size="sm" variant="ghost" :disabled="savingActivePane" @click="discardActivePane">
                <RotateCcw class="h-3.5 w-3.5" />
                <span>{{ t('settingsDiscardChanges') }}</span>
              </DfButton>
              <DfButton size="sm" variant="primary" :loading="savingActivePane" @click="saveActivePane">
                <Check class="h-3.5 w-3.5" />
                <span>{{ t('saveAction') }}</span>
              </DfButton>
            </div>
          </div>
        </Transition>
      </div>
    </div>
    </div>
  </DfPageShell>
</template>
