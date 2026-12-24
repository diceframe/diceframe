<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Plus, Trash2, Zap } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { configApi, pluginsApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { MirrorSource } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import { isNetworkSectionDirty } from './settingsDirty'

const { t } = useAppLocale()
const store = useSettingsStore()
const toast = useToastStore()

const proxyUrlDraft = ref('')
const proxyTestResult = ref<{ ok: boolean; text: string } | null>(null)
const mirrors = ref<MirrorSource[]>([])
const mirrorTestResults = ref<Record<string, { ok: boolean; text: string }>>({})
const newMirrorName = ref('')
const newMirrorRaw = ref('')
const newMirrorClone = ref('')
const busy = ref(false)

async function loadMirrors() {
  try {
    const res = await pluginsApi.mirrors()
    mirrors.value = res.mirrors || []
  } catch { /* ignore */ }
}

async function saveProxy(): Promise<boolean> {
  busy.value = true
  try {
    const patch: Record<string, unknown> = { proxy_enabled: Boolean(store.config.proxy_enabled) }
    if (proxyUrlDraft.value.trim()) patch.proxy_url = proxyUrlDraft.value.trim()
    await store.savePatch(patch)
    proxyUrlDraft.value = ''
    toast.success(t('settingsSaved'))
    return true
  } catch (err) { toast.error(errorMessage(err)); return false } finally { busy.value = false }
}

async function testProxy() {
  busy.value = true
  proxyTestResult.value = null
  try {
    const res = await configApi.test('proxy', proxyUrlDraft.value.trim() ? { proxy_url: proxyUrlDraft.value.trim() } : {})
    proxyTestResult.value = { ok: res.ok, text: res.message || res.error || (res.ok ? t('testSucceeded') : t('testFailed')) }
  } catch (err) {
    proxyTestResult.value = { ok: false, text: errorMessage(err) }
  } finally {
    busy.value = false
  }
}

async function clearProxy() {
  const ok = await toast.confirm({ title: t('networkProxy'), content: t('clearSelection'), danger: true })
  if (!ok) return
  busy.value = true
  try {
    await configApi.clearProxy()
    await store.load()
    toast.success(t('settingsSaved'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

async function addMirror(): Promise<boolean> {
  if (!newMirrorName.value.trim() || !newMirrorRaw.value.trim()) return false
  busy.value = true
  try {
    await pluginsApi.addMirror({
      name: newMirrorName.value.trim(),
      raw_prefix: newMirrorRaw.value.trim(),
      clone_prefix: newMirrorClone.value.trim() || newMirrorRaw.value.trim(),
      enabled: true,
    })
    newMirrorName.value = ''
    newMirrorRaw.value = ''
    newMirrorClone.value = ''
    await loadMirrors()
    toast.success(t('settingsSaved'))
    return true
  } catch (err) { toast.error(errorMessage(err)); return false } finally { busy.value = false }
}

async function toggleMirrorEnabled(m: MirrorSource) {
  if (!m.id) return
  try {
    await pluginsApi.updateMirror(m.id, { ...m, enabled: m.enabled === false })
    await loadMirrors()
  } catch (err) { toast.error(errorMessage(err)) }
}

async function testAllMirrors() {
  busy.value = true
  try {
    const res = await pluginsApi.testMirrors()
    const next: Record<string, { ok: boolean; text: string }> = {}
    for (const item of res.results || []) {
      const id = String(item.mirror_id || '')
      if (!id) continue
      next[id] = item.ok
        ? { ok: true, text: t('mirrorAvailable', { ms: item.elapsed_ms || 0 }) }
        : { ok: false, text: t('mirrorFailed', { reason: item.error || item.status || t('requestFailed') }) }
    }
    mirrorTestResults.value = next
    if (res.ok) toast.success(t('mirrorTestDone'))
    else toast.error(res.error || t('allMirrorTestsFailed'))
  } catch (err) { toast.error(errorMessage(err)) } finally { busy.value = false }
}

async function removeMirror(m: MirrorSource) {
  if (!m.id) return
  const ok = await toast.confirm({ title: t('delete'), content: m.name, danger: true })
  if (!ok) return
  try {
    await pluginsApi.removeMirror(m.id)
    await loadMirrors()
    toast.success(t('deleted'))
  } catch (err) { toast.error(errorMessage(err)) }
}

const isDirty = computed(() => {
  if (!store.loaded) return false
  return isNetworkSectionDirty(store.config, store.savedConfig, {
    proxyUrl: proxyUrlDraft.value,
    mirrorName: newMirrorName.value,
    mirrorRaw: newMirrorRaw.value,
    mirrorClone: newMirrorClone.value,
  })
})

async function save(): Promise<boolean> {
  let ok = true
  const proxyChanged = Boolean(store.config.proxy_enabled) !== Boolean(store.savedConfig.proxy_enabled) || Boolean(proxyUrlDraft.value.trim())
  if (proxyChanged) ok = await saveProxy()
  if (ok && newMirrorName.value.trim() && newMirrorRaw.value.trim()) ok = await addMirror()
  return ok
}

function resetDrafts() {
  proxyUrlDraft.value = ''
  newMirrorName.value = ''
  newMirrorRaw.value = ''
  newMirrorClone.value = ''
}

defineExpose({ isDirty, saving: busy, save, resetDrafts })

onMounted(() => { void loadMirrors() })
</script>

<template>
  <!-- NETWORK & MIRRORS (Duplicate pairing cards removed!) -->
  <div class="space-y-4">
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3 flex items-center justify-between gap-2">
        <h3 class="text-sm font-semibold">{{ t('networkProxy') }}</h3>
        <span v-if="store.config.proxy_source" class="px-2 py-0.5 rounded bg-[var(--bg-surface-2)] text-[11px] font-mono text-[var(--text-muted)]">
          {{ store.config.proxy_source }}
        </span>
      </header>
      <div class="px-4 py-3 flex items-center justify-between gap-4">
        <strong class="text-[13px] font-medium">{{ t('proxy') }}</strong>
        <DfSwitch :model-value="Boolean(store.config.proxy_enabled)" @update:model-value="store.config.proxy_enabled = $event" />
      </div>
      <div class="px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <strong class="text-[13px] font-medium">{{ t('proxyUrl') }}</strong>
        <div class="w-full sm:w-80"><DfInput v-model="proxyUrlDraft" :placeholder="store.config.proxy_url || 'http://127.0.0.1:7890'" /></div>
      </div>
      <div v-if="proxyTestResult" class="px-4 py-2.5 text-xs" :class="proxyTestResult.ok ? 'text-[var(--success)]' : 'text-[var(--danger)]'">
        {{ proxyTestResult.text }}
      </div>
      <footer class="px-4 py-3 bg-[var(--bg-canvas)]/35 flex flex-wrap gap-2 justify-between">
        <div class="flex gap-2">
          <DfButton size="sm" variant="outline" :loading="busy" @click="testProxy"><Zap class="h-3.5 w-3.5" /><span>{{ t('testConnection') }}</span></DfButton>
          <DfButton size="sm" variant="ghost" :loading="busy" @click="clearProxy">{{ t('clearSelection') }}</DfButton>
        </div>
        <DfButton size="sm" variant="primary" :loading="busy" @click="saveProxy">{{ t('saveAction') }}</DfButton>
      </footer>
    </section>

    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] divide-y divide-[var(--border-subtle)]">
      <header class="px-4 py-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-sm font-semibold">{{ t('pluginMirrorsTab') }}</h3>
          <p class="text-xs text-[var(--text-muted)]">{{ t('pluginMirrorSettingsLink') }}</p>
        </div>
        <DfButton size="xs" variant="outline" :loading="busy" @click="testAllMirrors">
          <Zap class="h-3.5 w-3.5" />
          <span>{{ t('testConnection') }}</span>
        </DfButton>
      </header>
      <div class="p-4 space-y-2.5">
        <div v-for="m in mirrors" :key="m.id || m.raw_prefix || m.url" class="flex items-center justify-between gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2.5">
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-2">
              <strong class="text-xs font-semibold truncate">{{ m.name }}</strong>
              <span
                v-if="m.id && mirrorTestResults[m.id]"
                class="px-1.5 py-0.5 rounded text-[10.5px] font-mono"
                :class="mirrorTestResults[m.id].ok ? 'bg-[var(--success-soft)] text-[var(--success)]' : 'bg-[var(--danger-soft)] text-[var(--danger)]'"
              >
                {{ mirrorTestResults[m.id].text }}
              </span>
            </div>
            <small class="block text-[11px] font-mono text-[var(--text-muted)] truncate">{{ m.raw_prefix || m.url }}</small>
            <small v-if="m.clone_prefix && m.clone_prefix !== m.raw_prefix" class="block text-[10.5px] font-mono text-[var(--text-muted)] truncate">{{ m.clone_prefix }}</small>
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <DfSwitch v-if="m.id" :model-value="m.enabled !== false" @update:model-value="toggleMirrorEnabled(m)" />
            <DfButton v-if="m.id" size="xs" variant="danger" :title="`${t('delete')} ${m.name || m.id}`" :aria-label="`${t('delete')} ${m.name || m.id}`" @click="removeMirror(m)">
              <Trash2 class="h-3.5 w-3.5" />
            </DfButton>
          </div>
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-2">
          <DfInput v-model="newMirrorName" :placeholder="t('name')" />
          <DfInput v-model="newMirrorRaw" :placeholder="t('mirrorRawPlaceholder')" />
          <div class="flex gap-2">
            <DfInput v-model="newMirrorClone" :placeholder="t('mirrorClonePlaceholder')" />
            <DfButton size="sm" variant="primary" :loading="busy" :disabled="!newMirrorName.trim() || !newMirrorRaw.trim()" :title="t('add')" :aria-label="t('add')" @click="addMirror">
              <Plus class="h-3.5 w-3.5" />
            </DfButton>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>
