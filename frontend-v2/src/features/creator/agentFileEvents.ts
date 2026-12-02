import type { AssistantEventRecord } from '@/composables/useAssistant'

export const CREATOR_FILE_MUTATION_TOOLS = new Set([
  'creator_project_update',
  'creator_manuscript_create',
  'creator_manuscript_patch',
  'creator_project_compile',
])

export interface AgentFileChangeEvent {
  tool: string
  paths: string[]
  revision?: number
}

function asStringList(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.filter((item): item is string => typeof item === 'string' && item.trim().length > 0)
}

export function extractAgentFileChange(event: AssistantEventRecord): AgentFileChangeEvent | null {
  if (event.event !== 'tool_result') return null
  const tool = typeof event.payload.tool === 'string' ? event.payload.tool : ''
  if (!CREATOR_FILE_MUTATION_TOOLS.has(tool)) return null
  if (event.payload.ok === false) return null

  const result = event.payload.result as Record<string, unknown> | undefined
  if (!result || result.ok === false) return null

  const seen = new Set<string>()
  const add = (path: string) => {
    const trimmed = path.trim()
    if (trimmed) seen.add(trimmed)
  }

  for (const path of asStringList(result.changed)) add(path)
  if (typeof result.path === 'string') add(result.path)
  for (const path of asStringList(result.compiled_paths)) add(path)

  if (!seen.size) {
    const project = result.project as Record<string, unknown> | undefined
    const resultFiles = (result.files ?? project?.files) as Record<string, unknown> | undefined
    if (resultFiles && typeof resultFiles === 'object') {
      for (const key of Object.keys(resultFiles)) add(key)
    }
  }

  const revision = typeof result.revision === 'number'
    ? result.revision
    : typeof (result.project as Record<string, unknown> | undefined)?.revision === 'number'
      ? Number((result.project as Record<string, unknown>).revision)
      : undefined

  if (!seen.size && tool !== 'creator_project_compile') return null
  return { tool, paths: [...seen], revision }
}
