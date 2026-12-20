import { onBeforeUnmount, ref, watch } from 'vue'
import { apiBlob } from '@/api/client'
import type { CharacterPortrait } from '@/api/types'
import { builtinPortraits, resolveBuiltinPortrait } from '@/utils/portraits'
import type { BattleToken } from './battleView'

function builtinPortraitUrl(portrait?: CharacterPortrait | null): string {
  if (!portrait || portrait.kind !== 'builtin' || !portrait.id) return ''
  const [storedRule, rawIndex] = String(portrait.id).split(':')
  const options = builtinPortraits(storedRule)
  const index = Number(rawIndex)
  if (!Number.isInteger(index) || index < 0 || index >= options.length) return ''
  return resolveBuiltinPortrait(portrait).image
}

/**
 * Resolves each grid token's roster portrait to a URL an SVG `<image>` can
 * load. Builtin portraits resolve synchronously; uploads, generated images and
 * plugin assets are fetched as blobs and revoked once a newer token set no
 * longer references them.
 */
export function useTokenPortraitUrls(tokens: () => BattleToken[]) {
  const portraitUrls = ref<Record<string, string>>({})
  const ownedBlobUrls = new Set<string>()
  let portraitLoadSeq = 0

  function commitPortraitUrls(next: Record<string, string>, seq: number): void {
    if (seq !== portraitLoadSeq) return
    portraitUrls.value = { ...next }
    const referenced = new Set<string>()
    for (const url of Object.values(next)) {
      if (url.startsWith('blob:')) {
        ownedBlobUrls.add(url)
        referenced.add(url)
      }
    }
    for (const url of [...ownedBlobUrls]) {
      if (!referenced.has(url)) {
        URL.revokeObjectURL(url)
        ownedBlobUrls.delete(url)
      }
    }
  }

  async function blobUrl(path: string): Promise<string> {
    const res = await apiBlob(path)
    return URL.createObjectURL(await res.blob())
  }

  async function resolvePortraitUrls(list: BattleToken[]): Promise<void> {
    const seq = ++portraitLoadSeq
    const next: Record<string, string> = {}
    const asyncLoads: Array<Promise<void>> = []
    for (const token of list) {
      const portrait = token.portrait
      if (!portrait?.kind) continue
      if (portrait.kind === 'builtin') {
        const url = builtinPortraitUrl(portrait)
        if (url) next[token.id] = url
        continue
      }
      let request: Promise<string> | null = null
      if (portrait.kind === 'upload' && portrait.asset_id) {
        request = blobUrl(`/avatars/${encodeURIComponent(portrait.asset_id)}`)
      } else if (portrait.kind === 'generated' && portrait.asset_id) {
        request = blobUrl(`/generated-images/${encodeURIComponent(portrait.asset_id)}`)
      } else if (portrait.kind === 'plugin' && portrait.plugin_id && portrait.path) {
        const clean = portrait.path.split('/').filter(Boolean).map(encodeURIComponent).join('/')
        request = blobUrl(`/plugins/assets/${encodeURIComponent(portrait.plugin_id)}/${clean}`)
      }
      if (!request) continue
      asyncLoads.push(request.then((url) => {
        if (seq !== portraitLoadSeq) {
          if (url.startsWith('blob:')) URL.revokeObjectURL(url)
          return
        }
        if (url) next[token.id] = url
      }).catch(() => {}))
    }
    // Keep synchronous (builtin) portraits visible while async loads run.
    portraitUrls.value = { ...next }
    if (!asyncLoads.length) {
      commitPortraitUrls(next, seq)
      return
    }
    await Promise.all(asyncLoads)
    commitPortraitUrls(next, seq)
  }

  watch(
    () => tokens().map(tok => `${tok.id}:${tok.portrait?.kind || ''}:${tok.portrait?.id || tok.portrait?.asset_id || tok.portrait?.path || ''}`).join('|'),
    () => { void resolvePortraitUrls(tokens()) },
    { immediate: true },
  )

  onBeforeUnmount(() => {
    portraitLoadSeq += 1
    for (const url of ownedBlobUrls) URL.revokeObjectURL(url)
    ownedBlobUrls.clear()
  })

  function urlFor(tokenId: string): string {
    return portraitUrls.value[tokenId] || ''
  }

  return { urlFor }
}
