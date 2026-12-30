<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { CheckCircle2, Package } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import SubmissionWizard from './SubmissionWizard.vue'
import { catalogApi, charactersApi, lorebookApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { downloadBlob } from '@/lib/browser'
import { LOCALE_OPTIONS, useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { CONTENT_PACK_ID_PATTERN } from './creatorTemplates'

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: [] }>()

const { locale, t } = useAppLocale()
const toast = useToastStore()

const loading = ref(false)
const busy = ref(false)
const errorText = ref('')

const packId = ref('')
const name = ref('')
const version = ref('0.1.0')
const description = ref('')
const format = ref<'package' | 'source'>('package')
const selectedWorld = ref('')
const selectedRule = ref('')
const selectedAdventures = ref<string[]>([])
const selectedBooks = ref<string[]>([])
const selectedCards = ref<string[]>([])
const includePortraits = ref(true)
const includeSceneImages = ref(true)
const includeMap = ref(true)
const supportedLocales = ref<string[]>([locale.value])
const license = ref('')

const worlds = ref<Array<Record<string, unknown>>>([])
const rules = ref<Array<Record<string, unknown>>>([])
const adventures = ref<Array<Record<string, unknown>>>([])
const books = ref<Array<Record<string, unknown>>>([])
const cards = ref<Array<Record<string, unknown>>>([])
const exported = ref<{ id: string; version: string; fileName: string; source: boolean } | null>(null)

const exportLanguage = ref<string>(locale.value)
const exportOptions = computed(() => LOCALE_OPTIONS.filter(option => supportedLocales.value.includes(option.value)))

function adventureKey(item: Record<string, unknown>): string {
  const sourceKind = String(item.source_kind || (item.custom ? 'user' : 'builtin'))
  const sourceId = String(item.source_id || '')
  const adventureId = String(item.adventure_id || item.id || '')
  return JSON.stringify([sourceKind, sourceId, adventureId])
}

function selectedAdventureRefs(): Array<{ adventure_id: string; source_kind: string; source_id: string }> {
  return selectedAdventures.value.flatMap((val) => {
    try {
      const [source_kind, source_id, adventure_id] = JSON.parse(val) as unknown[]
      if (typeof adventure_id !== 'string' || !adventure_id.trim()) return []
      return [{
        adventure_id,
        source_kind: typeof source_kind === 'string' ? source_kind : '',
        source_id: typeof source_id === 'string' ? source_id : '',
      }]
    } catch {
      return []
    }
  })
}

function toggleInList(list: string[], value: string) {
  const idx = list.indexOf(value)
  if (idx >= 0) list.splice(idx, 1)
  else list.push(value)
}

function toggleLocale(tag: string) {
  if (supportedLocales.value.includes(tag)) {
    if (supportedLocales.value.length > 1) {
      supportedLocales.value = supportedLocales.value.filter(item => item !== tag)
      if (exportLanguage.value === tag) exportLanguage.value = supportedLocales.value[0]!
    }
  } else {
    supportedLocales.value = [...supportedLocales.value, tag]
  }
}

async function loadResources() {
  loading.value = true
  errorText.value = ''
  try {
    const [w, r, a, b, c] = await Promise.allSettled([
      catalogApi.worlds(),
      catalogApi.rules(),
      catalogApi.adventures(),
      lorebookApi.books(undefined, true),
      charactersApi.listCards(),
    ])
    if (w.status === 'fulfilled') worlds.value = (w.value.worlds || w.value.templates || []) as Array<Record<string, unknown>>
    if (r.status === 'fulfilled') rules.value = (r.value.rules || []) as Array<Record<string, unknown>>
    if (a.status === 'fulfilled') adventures.value = a.value.adventures || []
    if (b.status === 'fulfilled') books.value = (b.value.books || b.value.lorebooks || []) as unknown as Array<Record<string, unknown>>
    if (c.status === 'fulfilled') cards.value = (c.value.cards || []) as unknown as Array<Record<string, unknown>>
  } catch (err) {
    errorText.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

async function runExport() {
  errorText.value = ''
  const id = packId.value.trim()
  const title = name.value.trim()
  if (!id || !title) {
    errorText.value = t('creatorExportNeedIdName')
    return
  }
  if (!CONTENT_PACK_ID_PATTERN.test(id)) {
    errorText.value = t('creatorExportIdInvalid')
    return
  }
  const hasAny = Boolean(
    selectedWorld.value || selectedRule.value || selectedAdventures.value.length
    || selectedBooks.value.length || selectedCards.value.length,
  )
  if (!hasAny) {
    errorText.value = t('creatorExportResourceRequired')
    return
  }
  const isSource = format.value === 'source'
  if (isSource && !license.value.trim()) {
    errorText.value = t('creatorExportLicenseRequired')
    return
  }
  busy.value = true
  try {
    const ver = version.value.trim() || '0.1.0'
    const resp = await catalogApi.exportPluginPackage({
      plugin_id: id,
      name: title,
      version: ver,
      description: description.value.trim(),
      world_id: selectedWorld.value,
      rule_id: selectedRule.value,
      adventure_ids: [],
      adventure_refs: selectedAdventureRefs(),
      lorebook_ids: selectedBooks.value,
      card_ids: selectedCards.value,
      include_portraits: includePortraits.value,
      include_scene_images: includeSceneImages.value,
      include_map: includeMap.value && Boolean(selectedWorld.value),
      flat: isSource,
      language: exportLanguage.value,
      supported_locales: supportedLocales.value,
      license: isSource ? license.value.trim() : '',
    })
    const blob = await resp.blob()
    const fileName = isSource ? `${id}-${ver}-src.zip` : `${id}-${ver}.dfplugin`
    downloadBlob(blob, fileName)
    exported.value = { id, version: ver, fileName, source: isSource }
    toast.success(t('creatorExportDoneTitle'))
  } catch (err) {
    errorText.value = errorMessage(err)
    toast.error(errorText.value)
  } finally {
    busy.value = false
  }
}

watch(() => props.open, (isOpen) => {
  if (isOpen) {
    exported.value = null
    errorText.value = ''
    exportLanguage.value = locale.value
    supportedLocales.value = [locale.value]
    license.value = ''
    void loadResources()
  }
}, { immediate: true })
</script>

<template>
  <DfModal :open="open" :title="t('creatorExportAdventureTitle')" width="max-w-2xl" @close="emit('close')">
    <div class="space-y-4 text-xs">
      <p v-if="errorText" class="rounded-lg border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-2.5 text-[var(--danger)]">
        {{ errorText }}
      </p>

      <template v-if="exported">
        <div class="rounded-xl border border-[var(--success)]/40 bg-[var(--success-soft)] p-3.5 flex items-center gap-2.5 text-[var(--success)]">
          <CheckCircle2 class="h-4 w-4 shrink-0" />
          <div>
            <strong class="block">{{ t('creatorExportDoneTitle') }}</strong>
            <span class="font-mono text-[11px]">{{ exported.fileName }}</span>
          </div>
        </div>
        <SubmissionWizard :plugin-id="exported.id" :version="exported.version" :file-name="exported.fileName" />
      </template>

      <template v-else>
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
          <DfField for-id="creator-export-id" :label="t('creatorExportId')" class="space-y-1">
            <template #default="{ id }">
              <DfInput :id="id" v-model="packId" placeholder="my-content-pack" />
            </template>
          </DfField>
          <DfField for-id="creator-export-name" :label="t('creatorExportName')" class="space-y-1">
            <template #default="{ id }">
              <DfInput :id="id" v-model="name" />
            </template>
          </DfField>
          <DfField for-id="creator-export-version" :label="t('creatorExportVersion')" class="space-y-1">
            <template #default="{ id }">
              <DfInput :id="id" v-model="version" placeholder="0.1.0" />
            </template>
          </DfField>
        </div>

        <DfField for-id="creator-export-description" :label="t('creatorExportDescription')" class="space-y-1">
          <template #default="{ id }">
            <DfTextarea :id="id" v-model="description" rows="2" class="rounded-lg p-2 text-xs" />
          </template>
        </DfField>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <DfField for-id="creator-export-world" :label="t('creatorExportWorld')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect :id="id" v-model="selectedWorld" size="sm">
                <option value="">—</option>
                <option v-for="w in worlds" :key="String(w.id || w.world_id)" :value="String(w.id || w.world_id)">
                  {{ w.name || w.world_name || w.id }}
                </option>
              </DfSelect>
            </template>
          </DfField>
          <DfField for-id="creator-export-rule" :label="t('creatorExportRule')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect :id="id" v-model="selectedRule" size="sm">
                <option value="">—</option>
                <option v-for="r in rules" :key="String(r.rule_id)" :value="String(r.rule_id)">
                  {{ r.rule_name || r.rule_id }}
                </option>
              </DfSelect>
            </template>
          </DfField>
        </div>

        <div v-if="adventures.length" class="space-y-1.5">
          <strong class="block text-[11px] text-[var(--text-secondary)]">{{ t('creatorExportAdventures') }}</strong>
          <div class="max-h-28 overflow-y-auto grid grid-cols-1 sm:grid-cols-2 gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2">
            <label v-for="a in adventures" :key="adventureKey(a)" class="inline-flex items-center gap-1.5 cursor-pointer">
              <DfSwitch
                :model-value="selectedAdventures.includes(adventureKey(a))"
                :label="String(a.name || a.title || a.adventure_id || '')"
                @update:model-value="toggleInList(selectedAdventures, adventureKey(a))"
              />
              <span class="truncate text-[var(--text-primary)]">{{ a.name || a.title || a.adventure_id }}</span>
            </label>
          </div>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <div v-if="books.length" class="space-y-1.5">
            <strong class="block text-[11px] text-[var(--text-secondary)]">{{ t('creatorExportBooks') }}</strong>
            <div class="max-h-28 overflow-y-auto space-y-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2">
              <label v-for="b in books" :key="String(b.id)" class="flex items-center gap-1.5 cursor-pointer">
                <DfSwitch
                  :model-value="selectedBooks.includes(String(b.id))"
                  :label="String(b.name || b.id || '')"
                  @update:model-value="toggleInList(selectedBooks, String(b.id))"
                />
                <span class="truncate text-[var(--text-primary)]">{{ b.name || b.id }}</span>
              </label>
            </div>
          </div>
          <div v-if="cards.length" class="space-y-1.5">
            <strong class="block text-[11px] text-[var(--text-secondary)]">{{ t('creatorExportCards') }}</strong>
            <div class="max-h-28 overflow-y-auto space-y-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2">
              <label v-for="c in cards" :key="String(c.id)" class="flex items-center gap-1.5 cursor-pointer">
                <DfSwitch
                  :model-value="selectedCards.includes(String(c.id))"
                  :label="String(c.character_name || c.name || c.id || '')"
                  @update:model-value="toggleInList(selectedCards, String(c.id))"
                />
                <span class="truncate text-[var(--text-primary)]">{{ c.character_name || c.name || c.id }}</span>
              </label>
            </div>
          </div>
        </div>

        <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5">
          <div class="flex flex-wrap gap-2">
            <label v-for="opt in LOCALE_OPTIONS" :key="opt.value" class="inline-flex items-center gap-1 cursor-pointer">
              <DfSwitch
                :model-value="supportedLocales.includes(opt.value)"
                :label="opt.label"
                @update:model-value="toggleLocale(opt.value)"
              />
              <span>{{ opt.label }}</span>
            </label>
          </div>
          <label class="flex items-center gap-2">
            <span>{{ t('creatorDefaultLocale') }}</span>
            <DfSelect v-model="exportLanguage" size="xs" class="w-32" :aria-label="t('creatorDefaultLocale')">
              <option v-for="opt in exportOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
            </DfSelect>
          </label>
          <DfSelect v-model="format" size="xs" class="w-40" :aria-label="t('creatorExportFormat')">
            <option value="package">{{ t('creatorExportFormatPackage') }}</option>
            <option value="source">{{ t('creatorExportFormatSource') }}</option>
          </DfSelect>
        </div>

        <template v-if="format === 'source'">
          <DfField for-id="creator-export-license" :label="t('creatorExportLicenseLabel')" class="space-y-1">
            <template #default="{ id }">
              <DfInput :id="id" v-model="license" placeholder="CC-BY-4.0" />
            </template>
          </DfField>
          <p class="-mt-2 text-[11px] text-[var(--text-secondary)]">{{ t('creatorExportLicenseSourceHint') }}</p>
        </template>

        <div class="flex flex-wrap items-center gap-4 text-[11.5px]">
          <label class="inline-flex items-center gap-2"><DfSwitch v-model="includePortraits" /><span>{{ t('includeContentPackPortraits') }}</span></label>
          <label class="inline-flex items-center gap-2"><DfSwitch v-model="includeSceneImages" /><span>{{ t('includeContentPackSceneImages') }}</span></label>
          <label class="inline-flex items-center gap-2"><DfSwitch v-model="includeMap" :disabled="!selectedWorld" /><span>{{ t('includeContentPackMap') }}</span></label>
        </div>
      </template>
    </div>

    <template #footer>
      <DfButton size="sm" variant="ghost" @click="emit('close')">{{ exported ? t('done') : t('cancel') }}</DfButton>
      <DfButton v-if="!exported" size="sm" variant="primary" :loading="busy || loading" @click="runExport">
        <Package class="h-3.5 w-3.5" />
        <span>{{ t('creatorExportAdventureAction') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>
