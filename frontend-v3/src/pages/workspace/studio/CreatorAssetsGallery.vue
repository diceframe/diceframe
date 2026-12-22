<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Image, Sparkles, Trash2, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { generationApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { fileToBase64, resolveAuthBlobUrl } from '@/api/sceneImages'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

interface AssetRecord {
  id: string
  kind: 'cover' | 'portrait' | 'battlemap'
  title: string
  url: string
  prompt?: string
}

const props = defineProps<{
  content: string
  busy?: boolean
}>()

const emit = defineEmits<{
  save: [nextContent: string]
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const items = ref<AssetRecord[]>([])
const previewUrls = ref<Record<string, string>>({})
const genKind = ref<'cover' | 'portrait' | 'battlemap'>('cover')
const genTitle = ref('')
const genPrompt = ref('')
const generating = ref(false)
const fileInput = ref<HTMLInputElement | null>(null)

function resolveAssetPreviews(list: AssetRecord[]) {
  for (const a of list) {
    if (!a.url.startsWith('/api/') || previewUrls.value[a.id]) continue
    const apiPath = a.url.replace(/^\/api/, '')
    void resolveAuthBlobUrl(apiPath).then((blobUrl) => {
      previewUrls.value = { ...previewUrls.value, [a.id]: blobUrl }
    }).catch(() => {})
  }
}

function syncFromContent(raw: string) {
  try {
    const parsed = JSON.parse(raw || '{}') as Record<string, unknown>
    if (Array.isArray(parsed.items)) {
      items.value = (parsed.items as Array<Record<string, unknown>>).map((row, idx) => ({
        id: String(row.id || `asset_${idx + 1}`),
        kind: (row.kind === 'portrait' || row.kind === 'battlemap' ? row.kind : 'cover'),
        title: String(row.title || ''),
        url: String(row.url || ''),
        prompt: typeof row.prompt === 'string' ? row.prompt : undefined,
      }))
      resolveAssetPreviews(items.value)
      return
    }
  } catch { /* ignore */ }
  items.value = []
}

watch(() => props.content, syncFromContent, { immediate: true })

function persist(nextItems: AssetRecord[]) {
  items.value = nextItems
  resolveAssetPreviews(nextItems)
  emit('save', `${JSON.stringify({ schema_version: 1, items: nextItems }, null, 2)}\n`)
}

const imageRequestOptions = computed(() =>
  genKind.value === 'portrait'
    ? { purpose: 'avatar', aspect_ratio: '1:1' }
    : genKind.value === 'battlemap'
      ? { purpose: 'map', aspect_ratio: '16:9' }
      : { purpose: 'scene', aspect_ratio: '16:9' },
)

async function generateArt() {
  const prompt = genPrompt.value.trim()
  if (!prompt || generating.value) return
  generating.value = true
  try {
    const res = await generationApi.generateImage(prompt, imageRequestOptions.value)
    const url = String(res.url || res.image_url || (res.asset_id ? `/api/generated-images/${encodeURIComponent(res.asset_id)}` : ''))
    if (!url) throw new Error(t('requestFailed'))
    persist([
      ...items.value,
      {
        id: `asset_${Date.now().toString(36)}`,
        kind: genKind.value,
        title: genTitle.value.trim() || prompt.slice(0, 32),
        url,
        prompt,
      },
    ])
    genTitle.value = ''
    genPrompt.value = ''
    toast.success(t('done'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    generating.value = false
  }
}

async function onUploadFile(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    const b64 = await fileToBase64(file)
    const mime = file.type || 'image/png'
    persist([
      ...items.value,
      {
        id: `asset_${Date.now().toString(36)}`,
        kind: genKind.value,
        title: genTitle.value.trim() || file.name.replace(/\.[^.]+$/, ''),
        url: `data:${mime};base64,${b64}`,
      },
    ])
    toast.success(t('done'))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

function removeAsset(id: string) {
  persist(items.value.filter(a => a.id !== id))
}
</script>

<template>
  <div class="space-y-4 text-xs" data-testid="creator-assets-gallery">
    <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-4 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 font-semibold text-[var(--text-primary)]">
          <Image class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('creatorAssetsGeneratorTitle') }}</span>
        </div>
        <div class="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-0.5 gap-0.5">
          <button
            v-for="k in (['cover', 'portrait', 'battlemap'] as const)"
            :key="k"
            type="button"
            class="h-6 px-2.5 rounded-md text-[11px] cursor-pointer"
            :class="genKind === k ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
            @click="genKind = k"
          >
            {{ t(`creatorAssetKind_${k}`) }}
          </button>
        </div>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
        <DfInput v-model="genTitle" :placeholder="t('creatorAssetTitlePlaceholder')" />
        <DfInput v-model="genPrompt" :placeholder="t('creatorAssetPromptPlaceholder')" class="sm:col-span-2" />
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <DfButton size="xs" variant="primary" :loading="generating" :disabled="!genPrompt.trim() || busy" @click="generateArt">
          <Sparkles class="h-3.5 w-3.5" />
          <span>{{ t('creatorAssetsAiGenerateBtn') }}</span>
        </DfButton>
        <input ref="fileInput" type="file" accept="image/*" class="hidden" @change="onUploadFile" />
        <DfButton size="xs" variant="outline" :disabled="busy" @click="fileInput?.click()">
          <Upload class="h-3.5 w-3.5" />
          <span>{{ t('creatorAssetsUploadBtn') }}</span>
        </DfButton>
      </div>
    </section>

    <div v-if="!items.length" class="rounded-2xl border border-dashed border-[var(--border-subtle)] py-12 text-center text-[var(--text-muted)] space-y-1">
      <Image class="h-7 w-7 mx-auto opacity-50" />
      <p>{{ t('creatorAssetsEmptyHint') }}</p>
    </div>

    <div v-else class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
      <article
        v-for="asset in items"
        :key="asset.id"
        class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 overflow-hidden flex flex-col"
      >
        <div class="aspect-video bg-[var(--bg-canvas)] overflow-hidden relative">
          <img :src="previewUrls[asset.id] || asset.url" :alt="asset.title" class="w-full h-full object-cover" />
          <span class="absolute top-2 left-2 px-2 py-0.5 rounded-md bg-[var(--bg-canvas)]/80 text-[10px] font-semibold text-[var(--text-primary)]">
            {{ t(`creatorAssetKind_${asset.kind}`) }}
          </span>
        </div>
        <div class="p-3 flex items-center justify-between gap-2">
          <div class="min-w-0">
            <div class="font-semibold text-[var(--text-primary)] truncate">{{ asset.title || asset.id }}</div>
            <p v-if="asset.prompt" class="text-[10.5px] text-[var(--text-muted)] truncate">{{ asset.prompt }}</p>
          </div>
          <button
            type="button"
            class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer shrink-0"
            :title="t('delete')"
            @click="removeAsset(asset.id)"
          >
            <Trash2 class="h-3.5 w-3.5" />
          </button>
        </div>
      </article>
    </div>
  </div>
</template>
