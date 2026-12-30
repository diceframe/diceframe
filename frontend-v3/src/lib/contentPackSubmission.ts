const REGISTRY_REPOSITORY = 'https://github.com/diceframe/diceframe-plugins'
const SUBMISSION_TITLE_PREFIX = '[Plugin Submission]'

export function contentPackSubmissionUrl(pluginId = '', repositoryUrl = ''): string {
  const query = new URLSearchParams({ template: 'add-plugin.yml' })
  const id = pluginId.trim()
  query.set('title', id ? `${SUBMISSION_TITLE_PREFIX} ${id}` : SUBMISSION_TITLE_PREFIX)
  if (id) query.set('plugin_id', id)
  const repository = repositoryUrl.trim()
  if (repository) query.set('repository', repository)
  return `${REGISTRY_REPOSITORY}/issues/new?${query.toString()}`
}

function guideUrl(locale: string, page: 'plugin-registry' | 'community-store'): string {
  const prefix = locale === 'zh-CN' ? '' : '/en'
  return `https://diceframe.com${prefix}/docs/${page}`
}

export function contentPackRegistryGuideUrl(locale: string): string {
  return guideUrl(locale, 'plugin-registry')
}

export function communityStoreGuideUrl(locale: string): string {
  return guideUrl(locale, 'community-store')
}
