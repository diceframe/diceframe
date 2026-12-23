<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ImagePlus, RotateCcw, Sparkles, Trash2 } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { charactersApi, generationApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { fileToBase64, resolveAuthBlobUrl } from '@/api/sceneImages'
import type { CharacterPortrait } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { builtinPortraits } from '@/utils/portraits'

const props = defineProps<{
  open: boolean
  characterName?: string
}>()

const emit = defineEmits<{
  close: []
  select: [portrait: CharacterPortrait | null]
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const aiPrompt = ref('')
const busy = ref(false)
const uploadInput = ref<HTMLInputElement | null>(null)
const userAvatars = ref<Array<{ asset_id: string; url: string; displayUrl: string; file_name?: string }>>([])
const presetPack = ref<'dnd5e' | 'freeform_fantasy' | 'freeform_wuxia' | 'freeform_coc' | 'freeform_cyberpunk' | 'tavern_free'>('dnd5e')
const presetStyle = ref<'anime' | 'realistic'>('anime')

const PRESET_PACKS = computed(() => [
  { id: 'dnd5e' as const, label: t('portraitPackFantasyRpg') },
  { id: 'freeform_fantasy' as const, label: t('portraitPackHighFantasy') },
  { id: 'freeform_wuxia' as const, label: t('portraitPackWuxia') },
  { id: 'freeform_coc' as const, label: t('portraitPackMystery') },
  { id: 'freeform_cyberpunk' as const, label: t('portraitPackCyberpunk') },
  { id: 'tavern_free' as const, label: t('portraitPackTavern') },
])

const presetPortraits = computed(() =>
  builtinPortraits(presetPack.value)
    .filter(item => item.style === presetStyle.value)
    .map(item => ({
      id: item.id,
      url: item.image,
    })),
)

async function loadUserAvatars() {
  try {
    const res = await charactersApi.listAvatars()
    const raw = res.avatars || []
    userAvatars.value = raw.map(a => ({
      asset_id: a.asset_id,
      url: a.url || `/api/avatars/${encodeURIComponent(a.asset_id)}`,
      displayUrl: '',
      file_name: a.file_name,
    }))
    for (const av of userAvatars.value) {
      void resolveAuthBlobUrl(`/avatars/${encodeURIComponent(av.asset_id)}`)
        .then((blobUrl) => { av.displayUrl = blobUrl })
        .catch(() => { av.displayUrl = av.url })
    }
  } catch {
    userAvatars.value = []
  }
}

async function generatePortrait() {
  if (!aiPrompt.value.trim()) return
  busy.value = true
  try {
    const res = await generationApi.generateImage(aiPrompt.value.trim(), { purpose: 'avatar', aspect_ratio: '1:1' })
    const assetId = res.asset_id || ''
    const url = res.url || res.image_url || (assetId ? `/api/generated-images/${encodeURIComponent(assetId)}` : '')
    emit('select', { kind: 'generated', asset_id: assetId, url })
    toast.success(t('aiGeneratePortrait'))
    emit('close')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function handleUpload(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  busy.value = true
  try {
    const fileData = await fileToBase64(file)
    const res = await charactersApi.uploadAvatar({
      file_data: fileData,
      file_name: file.name,
    })
    const assetId = res.portrait?.asset_id || res.asset_id || ''
    const url = res.portrait?.url || res.url || (assetId ? `/api/avatars/${encodeURIComponent(assetId)}` : '')
    emit('select', { kind: 'upload', asset_id: assetId, url, path: res.portrait?.path || res.path })
    toast.success(t('saved'))
    await loadUserAvatars()
    emit('close')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
    ;(e.target as HTMLInputElement).value = ''
  }
}

async function removeUserAvatar(assetId: string) {
  try {
    await charactersApi.deleteAvatar(assetId)
    userAvatars.value = userAvatars.value.filter(a => a.asset_id !== assetId)
    toast.success(t('deleted'))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

watch(() => props.open, (isOpen) => {
  if (isOpen) void loadUserAvatars()
})
</script>

<template>
  <DfModal :open="open" :title="t('portraitPicker')" width="max-w-xl" @close="emit('close')">
    <input ref="uploadInput" type="file" accept="image/*" class="hidden" @change="handleUpload" />
    <div class="space-y-4">
      <!-- AI Portrait Generation -->
      <div class="space-y-1.5">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('aiGeneratePortrait') }}</label>
        <div class="flex gap-2">
          <DfInput v-model="aiPrompt" :placeholder="characterName || t('characterNamePlaceholder')" class="flex-1" @keydown.enter.prevent="generatePortrait" />
          <DfButton size="sm" variant="primary" :loading="busy" :disabled="!aiPrompt.trim()" @click="generatePortrait">
            <Sparkles class="h-3.5 w-3.5" /><span>{{ t('aiGeneratePortrait') }}</span>
          </DfButton>
        </div>
      </div>

      <!-- Custom Upload & Reset -->
      <div class="flex items-center gap-2">
        <DfButton size="sm" variant="outline" :loading="busy" @click="uploadInput?.click()">
          <ImagePlus class="h-3.5 w-3.5" /><span>{{ t('uploadPortrait') }}</span>
        </DfButton>
        <DfButton size="sm" variant="ghost" @click="emit('select', null); emit('close')">
          <RotateCcw class="h-3.5 w-3.5" /><span>{{ t('resetDefaultCover') }}</span>
        </DfButton>
      </div>

      <!-- User Uploaded Avatar Library -->
      <div v-if="userAvatars.length" class="space-y-2">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('uploadPortrait') }} ({{ userAvatars.length }})</label>
        <div class="grid grid-cols-4 sm:grid-cols-5 gap-2">
          <div
            v-for="av in userAvatars"
            :key="av.asset_id"
            class="group relative aspect-square rounded-xl overflow-hidden border border-[var(--border-subtle)] hover:border-[var(--accent-strong)] transition-all"
          >
            <button
              type="button"
              class="w-full h-full cursor-pointer"
              @click="emit('select', { kind: 'upload', asset_id: av.asset_id, url: av.url }); emit('close')"
            >
              <img v-if="av.displayUrl" :src="av.displayUrl" :alt="av.file_name || av.asset_id" class="w-full h-full object-cover" />
            </button>
            <button
              type="button"
              class="absolute top-1 right-1 h-6 w-6 rounded-md bg-black/70 text-rose-300 grid place-items-center opacity-0 group-hover:opacity-100 transition-opacity cursor-pointer"
              :aria-label="t('deleteAvatarAction')"
              @click.stop="removeUserAvatar(av.asset_id)"
            >
              <Trash2 class="h-3 w-3" />
            </button>
          </div>
        </div>
      </div>

      <!-- Curated Preset Character Portraits (48 portraits across 6 packs × 2 styles) -->
      <div class="space-y-2.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('builtinPortraits') }}</label>
          <div class="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-0.5 text-[11px]">
            <button
              type="button"
              class="h-6 px-2.5 rounded-md cursor-pointer"
              :class="presetStyle === 'anime' ? 'bg-[var(--bg-surface-1)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
              @click="presetStyle = 'anime'"
            >
              {{ t('portraitStyleAnime') }}
            </button>
            <button
              type="button"
              class="h-6 px-2.5 rounded-md cursor-pointer"
              :class="presetStyle === 'realistic' ? 'bg-[var(--bg-surface-1)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
              @click="presetStyle = 'realistic'"
            >
              {{ t('portraitStyleRealistic') }}
            </button>
          </div>
        </div>
        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="pack in PRESET_PACKS"
            :key="pack.id"
            type="button"
            class="h-7 px-2.5 rounded-lg border text-[11px] cursor-pointer transition-colors"
            :class="presetPack === pack.id
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
            @click="presetPack = pack.id"
          >
            {{ pack.label }}
          </button>
        </div>
        <div class="grid grid-cols-4 gap-2.5">
          <button
            v-for="item in presetPortraits"
            :key="item.id"
            type="button"
            class="aspect-square rounded-xl overflow-hidden border border-[var(--border-subtle)] hover:border-[var(--accent-strong)] transition-all cursor-pointer"
            @click="emit('select', { kind: 'builtin', id: item.id, url: item.url }); emit('close')"
          >
            <img :src="item.url" :alt="item.id" class="w-full h-full object-cover" />
          </button>
        </div>
      </div>
    </div>
    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('close') }}</DfButton>
    </template>
  </DfModal>
</template>
