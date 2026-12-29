import { computed, type Ref } from 'vue'
import { buildProjectBlueprint } from '@/features/creator/blueprintNav'
import { detectStudioProjectKind } from './useCreatorCopilot'
import type { CreatorValidation } from './creatorToolResults'

export function useCreatorProjectSummary(
  project: Ref<Record<string, unknown> | null>,
  projectId: Ref<string>,
  validation: Ref<CreatorValidation | null>,
  playtestedOk: Ref<boolean>,
) {
  const validatedOk = computed(() => validation.value?.ok && validation.value.revision === project.value?.revision)
  const projectFiles = computed<Array<{ path: string; content: string }>>(() => {
    const p = project.value
    if (!p) return []
    const out: Array<{ path: string; content: string }> = []
    const rawFiles = p.files
    if (Array.isArray(rawFiles)) {
      for (const f of rawFiles) {
        if (typeof f === 'string') out.push({ path: f, content: '' })
        else if (f && typeof f === 'object') {
          const rec = f as Record<string, unknown>
          out.push({ path: String(rec.path || rec.name || 'file'), content: String(rec.content ?? JSON.stringify(rec, null, 2)) })
        }
      }
    } else if (rawFiles && typeof rawFiles === 'object') {
      for (const [k, v] of Object.entries(rawFiles as Record<string, unknown>)) {
        out.push({ path: k, content: typeof v === 'string' ? v : JSON.stringify(v, null, 2) })
      }
    }
    return out.sort((a, b) => (a.path === 'plugin.json' ? -1 : b.path === 'plugin.json' ? 1 : a.path.localeCompare(b.path)))
  })
  const blueprint = computed(() =>
    buildProjectBlueprint(projectFiles.value, { validated: validatedOk.value, playtested: playtestedOk.value }),
  )
  const projectKind = computed(() => detectStudioProjectKind(projectFiles.value))
  const manifestContent = computed(() => projectFiles.value.find(f => f.path === 'plugin.json')?.content || '{}')
  const assetsFilePath = computed(() => projectFiles.value.find(f => /(^|\/)content\/assets\/[^/]+\.json$/i.test(f.path))?.path || 'content/assets/gallery.json')
  const assetsContent = computed(() => projectFiles.value.find(f => f.path === assetsFilePath.value)?.content || '{"schema_version":1,"items":[]}')

  const manifestMeta = computed(() => ({
    id: blueprint.value.id || projectId.value || 'my-pack',
    name: blueprint.value.name || String(project.value?.name || projectId.value || 'my-pack'),
    description: blueprint.value.description,
    version: blueprint.value.version || '0.1.0',
    fileName: `${blueprint.value.id || projectId.value || 'my-pack'}-${blueprint.value.version || '0.1.0'}.dfplugin`,
  }))

  return { projectFiles, blueprint, projectKind, manifestContent, manifestMeta, assetsContent, assetsFilePath }
}
