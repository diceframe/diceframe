<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { CloudDownload, ExternalLink, Package, Palette, Play, Power, RefreshCw, Search, Settings2, Trash2, Upload, Wrench } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfMoreMenu from '@/components/ui/DfMoreMenu.vue'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import PluginConfigModal from './PluginConfigModal.vue'
import PluginHubDetailModal from './PluginHubDetailModal.vue'
import PluginInstalledRow from './PluginInstalledRow.vue'
import PluginMarketCard from './PluginMarketCard.vue'
import PluginThemesPicker from '@/components/common/PluginThemesPicker.vue'
import TunnelStatusCard from '@/components/common/TunnelStatusCard.vue'
import { renderMarkdown } from '@/lib/markdown'
import { useAppLocale } from '@/lib/i18n'
import { BUILTIN_SKINS } from '@/lib/theme'
import { usePluginsPage } from './usePluginsPage'

const router = useRouter()
const { t } = useAppLocale()
const {
  skin, setSkin, activeTab, installed, market, contentItems, lorebooks, targetBookId, pluginThemes,
  tools, uiExtensions, uiDiagnostics, tunnelInfo, search, categoryFilter, loading, loaded, loadError,
  busyId, docsModal, hubDetailModal, hubDetailLoading, hubDetailBusy, uninstallTarget, uninstallDeleteData,
  postInstallPrompt, postInstallEnabling, updatingAll,
  configModal, localInstallOpen, localFile, localOverwrite, toolArgs, toolResult, pluginTaskRunning,
  pluginTypeLabel, pluginUpdates, updatableCount, updatablePlugins, filteredInstalled, filteredMarket,
  loadAll, restartPlugin, clearPluginCardCache, importAllPluginContent, rescanAll, openDocs, openConfig,
  updatePlugin, updateAllPlugins, submitLocalInstall, openHubDetail, closeHubDetail, rateHubItem, likeHubItem,
  importPluginContentItem, runPluginTool, refreshTunnelStatus, togglePlugin, installItem,
  enablePostInstallPlugin, configurePostInstallPlugin, openUninstallModal, confirmUninstallPlugin,
} = usePluginsPage()

const headerMoreItems = computed<DfMoreMenuItem[]>(() => [
  { id: 'mirrors', label: t('pluginMirrorSettingsLink'), icon: ExternalLink, onSelect: () => { void router.push('/settings?section=network') } },
  { id: 'rescan', label: t('rescanPlugins'), icon: Wrench, disabled: loading.value, onSelect: rescanAll },
  { id: 'refresh', label: t('refresh'), icon: RefreshCw, disabled: loading.value, dividerBefore: true, onSelect: loadAll },
])
</script>

<template>
  <DfPageShell eyebrow="EXTENSIONS & PLUGINS" :title="t('settingsSectionPlugins')" :subtitle="t('pluginsLead')">
    <template #actions>
      <DfButton size="sm" variant="outline" @click="localInstallOpen = true"><Upload class="h-4 w-4" /><span>{{ t('pluginInstallLocal') }}</span></DfButton>
      <DfMoreMenu :items="headerMoreItems" size="sm" width="w-48" :busy="loading" />
    </template>

    <!-- 5 Segmented Tabs + Search -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="inline-flex flex-nowrap overflow-x-auto df-no-scrollbar max-w-full sm:flex-wrap items-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-1 gap-1">
        <button type="button" class="h-8 px-3 shrink-0 whitespace-nowrap rounded-lg text-xs font-semibold cursor-pointer inline-flex items-center gap-1.5" :class="activeTab === 'installed' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'installed'">
          <span>{{ t('pluginsInstalledTab') }} ({{ installed.length }})</span>
          <span v-if="updatableCount" class="px-1.5 py-0.25 rounded-full bg-[var(--warning-soft)] text-[var(--warning)] text-[10.5px] font-bold">{{ updatableCount }}</span>
        </button>
        <button type="button" class="h-8 px-3 shrink-0 whitespace-nowrap rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'marketplace' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'marketplace'">{{ t('pluginMarketplaceTab') }} ({{ market.length }})</button>
        <button type="button" class="h-8 px-3 shrink-0 whitespace-nowrap rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'content' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'content'">{{ t('pluginContentTab') }} ({{ contentItems.length }})</button>
        <button type="button" class="h-8 px-3 shrink-0 whitespace-nowrap rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'themes' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'themes'">{{ t('pluginThemesTab') }}</button>
        <button type="button" class="h-8 px-3 shrink-0 whitespace-nowrap rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'tools' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'tools'">{{ t('pluginToolsTab') }} ({{ tools.length }})</button>
        <button type="button" class="h-8 px-3 shrink-0 whitespace-nowrap rounded-lg text-xs font-semibold cursor-pointer" :class="activeTab === 'ui' ? 'bg-[var(--bg-surface-2)] text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'" @click="activeTab = 'ui'">{{ t('pluginUiTab') }} ({{ uiExtensions.length }})</button>
      </div>

      <div class="relative w-full sm:w-64">
        <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
        <DfInput v-model="search" type="search" :placeholder="t('pluginSearchPlaceholder')" :aria-label="t('search')" class="h-9 rounded-lg pl-8 pr-3 text-xs" />
      </div>
    </div>

    <DfLoadingState :loading="loading" :loaded="loaded" :error="loadError" variant="cards" :count="6" @retry="loadAll">

      <!-- Category Filter Pills for Installed & Marketplace -->
      <div v-if="activeTab === 'installed' || activeTab === 'marketplace'" class="flex flex-nowrap overflow-x-auto df-no-scrollbar max-w-full sm:flex-wrap items-center gap-1.5">
        <button
          v-for="cat in ([
            { id: 'all', label: t('pluginCatAll') },
            { id: 'channel', label: t('pluginCatChannel') },
            { id: 'ruleset', label: t('pluginCatRuleset') },
            { id: 'content', label: t('pluginCatContent') },
            { id: 'tool', label: t('pluginCatTool') },
            { id: 'theme', label: t('pluginCatTheme') },
          ] as const)"
          :key="cat.id"
          type="button"
          class="h-7 px-3 shrink-0 whitespace-nowrap rounded-lg border text-xs transition-colors cursor-pointer"
          :class="categoryFilter === cat.id
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
          @click="categoryFilter = cat.id"
        >
          {{ cat.label }}
        </button>
      </div>

      <!-- TAB 1: Installed -->
      <div v-if="activeTab === 'installed'" class="space-y-2.5">
        <div
          v-if="updatableCount > 0"
          role="status"
          class="rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 text-xs"
        >
          <span class="font-medium text-[var(--warning)]">
            {{ t('pluginUpdatesAvailableBanner', { count: updatableCount }) }}
          </span>
          <DfButton
            v-if="updatablePlugins.length > 0"
            size="xs"
            variant="primary"
            :loading="updatingAll"
            @click="updateAllPlugins"
          >
            <CloudDownload class="h-3.5 w-3.5" />
            <span>{{ t('pluginUpdateAll') }} ({{ updatablePlugins.length }})</span>
          </DfButton>
        </div>
        <p v-if="!filteredInstalled.length" class="rounded-xl border border-dashed border-[var(--border-default)] bg-[var(--bg-surface-1)] py-12 text-center text-xs text-[var(--text-muted)]">{{ t('noPluginsAvailable') }}</p>
        <PluginInstalledRow
          v-for="p in filteredInstalled"
          :key="p.id"
          :plugin="p"
          :busy="busyId === p.id"
          :task-running="pluginTaskRunning(p.id)"
          :type-label="pluginTypeLabel(p.plugin_type)"
          :update-info="pluginUpdates[p.id]"
          @clear-cache="clearPluginCardCache(p)"
          @docs="openDocs(p)"
          @config="openConfig(p)"
          @restart="restartPlugin(p)"
          @update="updatePlugin(p)"
          @uninstall="openUninstallModal(p)"
          @toggle="togglePlugin(p, $event)"
        />
      </div>

      <!-- TAB 2: Marketplace -->
      <div v-else-if="activeTab === 'marketplace'" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
        <PluginMarketCard
          v-for="item in filteredMarket"
          :key="item.id"
          :item="item"
          :busy="busyId === item.id"
          :task-running="pluginTaskRunning(item.id)"
          :update-info="pluginUpdates[item.id]"
          @detail="openHubDetail"
          @install="installItem"
        />
      </div>

      <!-- TAB 3: Plugin Content with Target Lorebook & Import All -->
      <div v-else-if="activeTab === 'content'" class="space-y-3.5">
        <div v-if="contentItems.length" class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 text-xs">
          <div class="flex flex-wrap items-center gap-2 w-full sm:w-auto">
            <span class="text-[var(--text-secondary)]">{{ t('pluginTargetBook') }}:</span>
            <div class="flex-1 min-w-0 sm:flex-none sm:w-52">
              <DfSelect v-model="targetBookId" size="xs" :aria-label="t('pluginTargetBook')">
                <option value="">{{ t('optional') }}</option>
                <option v-for="b in lorebooks" :key="b.id" :value="b.id">{{ b.name }}</option>
              </DfSelect>
            </div>
          </div>
          <DfButton size="xs" variant="primary" :loading="busyId === '__import_all__'" @click="importAllPluginContent">
            <CloudDownload class="h-3.5 w-3.5" /><span>{{ t('pluginImportAll') }}</span>
          </DfButton>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
          <p v-if="!contentItems.length" class="col-span-full df-glass-panel rounded-2xl py-12 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
          <article v-for="(item, idx) in contentItems" :key="idx" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 flex flex-col justify-between gap-3">
            <div class="space-y-1">
              <div class="flex items-center gap-2"><Package class="h-4 w-4 text-[var(--accent-strong)]" /><strong class="text-sm text-[var(--text-primary)] truncate">{{ item.name || item.title || item.id }}</strong></div>
              <p class="text-xs text-[var(--text-muted)] line-clamp-2">{{ item.description || item.kind || '' }}</p>
            </div>
            <DfButton size="xs" variant="primary" :loading="busyId === String(item.id || item.name)" @click="importPluginContentItem(item)">{{ t('import') }}</DfButton>
          </article>
        </div>
      </div>

      <!-- TAB 4: Themes & Skins -->
      <div v-else-if="activeTab === 'themes'" class="space-y-4">
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
          <button
            v-for="s in BUILTIN_SKINS"
            :key="s.id"
            type="button"
            class="rounded-2xl border p-4 text-left space-y-2 transition-all cursor-pointer"
            :class="skin === s.id ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/45 ring-2 ring-[var(--accent-soft)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--accent-border)]'"
            @click="setSkin(s.id)"
          >
            <div class="flex items-center justify-between">
              <strong class="text-sm font-bold text-[var(--text-primary)] inline-flex items-center gap-1.5"><Palette class="h-4 w-4 text-[var(--accent-strong)]" />{{ t(s.nameKey) }}</strong>
              <span class="flex gap-1">
                <span v-for="(sw, i) in s.swatches" :key="i" class="h-3.5 w-3.5 rounded-full border border-white/20" :style="{ backgroundColor: sw }" />
              </span>
            </div>
            <p class="text-xs text-[var(--text-muted)]">{{ t(s.descKey) }}</p>
          </button>
        </div>
        <PluginThemesPicker :themes="pluginThemes" variant="cards" />
      </div>

      <!-- TAB 5: Plugin Tools + Tunnel Status Card -->
      <div v-else-if="activeTab === 'tools'" class="space-y-4">
        <TunnelStatusCard :tunnel-info="tunnelInfo" :loading="busyId === 'tunnel'" surface="glass" @refresh="refreshTunnelStatus" />

        <p v-if="!tools.length" class="df-glass-panel rounded-2xl py-12 text-center text-xs text-[var(--text-muted)]">{{ t('pluginNoToolsHint') }}</p>
        <div v-else class="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          <article v-for="(tool, idx) in tools" :key="idx" class="df-glass-panel rounded-2xl p-4 space-y-2.5">
            <div class="flex items-start justify-between gap-3">
              <div class="min-w-0">
                <strong class="block text-sm font-semibold text-[var(--text-primary)] truncate">{{ tool.name || tool.tool_name }}</strong>
                <p class="text-xs text-[var(--text-muted)]">{{ tool.description || tool.plugin_id }}</p>
              </div>
              <DfButton size="xs" variant="primary" :loading="busyId === `${tool.plugin_id}:${tool.name || tool.tool_name}`" @click="runPluginTool(tool)">
                <Play class="h-3.5 w-3.5" /><span>{{ t('pluginRunTool') }}</span>
              </DfButton>
            </div>
            <DfInput v-model="toolArgs[`${tool.plugin_id}:${tool.name || tool.tool_name}`]" :placeholder="t('pluginJsonArgsPlaceholder')" />
          </article>
        </div>
        <pre v-if="toolResult" class="df-glass-panel rounded-2xl p-4 text-xs font-mono text-[var(--text-secondary)] overflow-x-auto">{{ toolResult }}</pre>
      </div>

      <!-- TAB 6: Plugin UI Extensions & Diagnostics -->
      <div v-else class="space-y-4">
        <p v-if="!uiExtensions.length && !uiDiagnostics.length" class="df-glass-panel rounded-2xl py-12 text-center text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
        <div v-if="uiExtensions.length" class="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          <article v-for="(ext, idx) in uiExtensions" :key="idx" class="df-glass-panel rounded-2xl p-4 space-y-1.5 text-xs">
            <div class="flex items-center justify-between gap-2">
              <strong class="text-sm font-semibold text-[var(--text-primary)]">{{ ext.title || ext.name || ext.id }}</strong>
              <span class="px-2 py-0.5 rounded bg-[var(--accent-soft)] text-[var(--accent-strong)] font-mono text-[10.5px]">{{ ext.slot || ext.plugin_id }}</span>
            </div>
            <p class="text-[var(--text-muted)]">{{ ext.description || ext.url || ext.component || '' }}</p>
          </article>
        </div>
        <div v-if="uiDiagnostics.length" class="rounded-2xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] p-4 space-y-1.5 text-xs">
          <strong class="text-[var(--warning)]">{{ t('modWarningsTitle') }} ({{ uiDiagnostics.length }})</strong>
          <pre class="font-mono text-[11px] text-[var(--text-secondary)] overflow-auto max-h-44">{{ JSON.stringify(uiDiagnostics, null, 2) }}</pre>
        </div>
      </div>
    </DfLoadingState>

    <!-- Docs Modal -->
    <DfModal :open="Boolean(docsModal)" :title="docsModal?.title || ''" width="max-w-2xl" @close="docsModal = null">
      <div class="df-prose text-sm" v-html="renderMarkdown(docsModal?.content || '')" />
    </DfModal>

    <!-- Hub Detail Modal (Stats, Star Rating, Like, Security, README) -->
    <PluginHubDetailModal
      :item="hubDetailModal"
      :loading="hubDetailLoading"
      :busy="hubDetailBusy && hubDetailModal ? String(hubDetailModal.id || '') : busyId"
      :plugin-type-label="pluginTypeLabel"
      @close="closeHubDetail"
      @install="installItem"
      @rate="rateHubItem"
      @toggle-like="likeHubItem"
    />

    <!-- Post-Install Enable Prompt Modal -->
    <DfModal :open="Boolean(postInstallPrompt)" :title="t('pluginPostInstallTitle')" width="max-w-md" @close="postInstallPrompt = null">
      <div v-if="postInstallPrompt" class="space-y-2 text-xs">
        <p class="text-[var(--text-primary)] leading-relaxed">
          {{ t('pluginPostInstallBody', { name: postInstallPrompt.name || postInstallPrompt.id }) }}
        </p>
        <p class="font-mono text-[11px] text-[var(--text-muted)]">{{ postInstallPrompt.id }}</p>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="postInstallPrompt = null">{{ t('pluginEnableLater') }}</DfButton>
        <DfButton variant="outline" @click="configurePostInstallPlugin">
          <Settings2 class="h-3.5 w-3.5" /><span>{{ t('pluginConfigureFirst') }}</span>
        </DfButton>
        <DfButton variant="primary" :loading="postInstallEnabling" @click="enablePostInstallPlugin">
          <Power class="h-3.5 w-3.5" /><span>{{ t('pluginEnableNow') }}</span>
        </DfButton>
      </template>
    </DfModal>

    <!-- Uninstall Plugin Confirmation Modal with delete_data option -->
    <DfModal :open="Boolean(uninstallTarget)" :title="t('uninstallPlugin')" width="max-w-md" @close="uninstallTarget = null">
      <div v-if="uninstallTarget" class="space-y-3 text-xs">
        <p class="text-[var(--text-primary)]">
          {{ t('confirmUninstallPlugin', { name: uninstallTarget.name || uninstallTarget.id }) }}
        </p>
        <p class="font-mono text-[11px] text-[var(--text-muted)]">{{ uninstallTarget.id }}</p>
        <label class="flex items-start gap-2 rounded-lg border border-[var(--danger)]/35 bg-[var(--danger-soft)]/60 p-2.5 cursor-pointer">
          <DfSwitch v-model="uninstallDeleteData" :label="t('pluginUninstallDeleteData')" class="mt-0.5" />
          <span class="text-[var(--text-primary)] leading-relaxed">{{ t('pluginUninstallDeleteData') }}</span>
        </label>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="uninstallTarget = null">{{ t('cancel') }}</DfButton>
        <DfButton variant="danger" :loading="Boolean(uninstallTarget && busyId === uninstallTarget.id)" @click="confirmUninstallPlugin">
          <Trash2 class="h-3.5 w-3.5" /><span>{{ t('uninstallPlugin') }}</span>
        </DfButton>
      </template>
    </DfModal>

    <!-- Schema-driven + JSON Config Modal -->
    <PluginConfigModal :config="configModal" @close="configModal = null" @saved="loadAll" />

    <!-- Local Plugin Package Installer Modal -->
    <DfModal :open="localInstallOpen" :title="t('pluginInstallLocal')" width="max-w-md" @close="localInstallOpen = false">
      <div class="space-y-3 text-xs">
        <DfFilePicker v-model:file="localFile" accept=".dfplugin,.zip" />
        <label class="inline-flex items-center gap-2 cursor-pointer">
          <DfSwitch v-model="localOverwrite" :label="t('pluginOverwriteExisting')" />
          <span>{{ t('pluginOverwriteExisting') }}</span>
        </label>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="localInstallOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="busyId === 'local'" :disabled="!localFile" @click="submitLocalInstall">{{ t('install') }}</DfButton>
      </template>
    </DfModal>
  </DfPageShell>
</template>
