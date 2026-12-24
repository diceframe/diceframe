import { i18n, normalizeLocale } from '@/lib/i18n'

export type CreatorScaffoldKind = 'manuscript' | 'adventure' | 'rule' | 'gameplay' | 'toolkit'

export const CREATOR_SCAFFOLD_KINDS: readonly CreatorScaffoldKind[] = [
  'manuscript',
  'adventure',
  'rule',
  'gameplay',
  'toolkit',
]

export const SUBMISSION_REPOSITORY = 'https://github.com/diceframe/diceframe-plugins'
const SUBMISSION_TITLE_PREFIX = '[Plugin Submission]'
const SUBMISSION_TEMPLATE = 'add-plugin.yml'

export const CONTENT_PACK_ID_PATTERN = /^[a-z0-9]+(?:-[a-z0-9]+)*$/

export function contentPackSubmissionUrl(pluginId = '', repositoryUrl = ''): string {
  const query = new URLSearchParams({ template: SUBMISSION_TEMPLATE })
  const id = pluginId.trim()
  query.set('title', id ? `${SUBMISSION_TITLE_PREFIX} ${id}` : SUBMISSION_TITLE_PREFIX)
  if (id) query.set('plugin_id', id)
  const repository = repositoryUrl.trim()
  if (repository) query.set('repository', repository)
  return `${SUBMISSION_REPOSITORY}/issues/new?${query.toString()}`
}

export function parseGithubRepository(repoUrl: string): { owner: string; repo: string } | null {
  const match = repoUrl
    .trim()
    .match(/^(?:https?:\/\/)?(?:www\.)?github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/i)
  if (!match) return null
  return { owner: match[1], repo: match[2] }
}

export function creatorSlug(name: string): string {
  const raw = name.trim()
  const slug = raw.toLowerCase().replace(/\s+/g, '-').replace(/[^a-z0-9-]/g, '')
  const codeSlug = Array.from(raw)
    .filter(ch => (ch.codePointAt(0) || 0) > 0x7f)
    .map(ch => ch.codePointAt(0)?.toString(16) || '')
    .filter(Boolean)
    .join('-')
  if (slug && !codeSlug) return slug.slice(0, 56)
  if (slug && codeSlug) return `${slug}-${codeSlug}`.slice(0, 56)
  return codeSlug ? `pack-${codeSlug}`.slice(0, 56) : 'my-pack'
}

export function buildCreatorScaffold(
  kind: CreatorScaffoldKind,
  name: string,
  description = '',
  locale?: string,
): Record<string, string> {
  const slug = creatorSlug(name)
  const lang = normalizeLocale(locale) || i18n.global.locale.value
  const t = (key: string) => i18n.global.t(key, {}, { locale: lang })
  if (kind === 'manuscript') {
    return {
      'plugin.json': JSON.stringify({
        schema_version: 1,
        content_schema_version: 2,
        locale_schema_version: 1,
        default_locale: lang,
        id: slug,
        name,
        version: '0.1.0',
        description,
        kind: 'adventure',
        plugin_type: 'content-pack',
        content_profile: 'adventure-module',
        content_delivery_mode: 'catalog',
        contributes: {},
      }, null, 2),
      'manuscript/01-opening.md': [
        `# ${name}`,
        '',
        t('creatorExampleAct'),
        '',
        t('creatorExampleScene'),
        '',
        description || t('creatorExampleDraft'),
        '',
      ].join('\n'),
      'README.md': `# ${name}\n\n${description || ''}\n`,
    }
  }
  if (kind === 'adventure') {
    const adventureRoot = `adventures/${slug}`
    return {
      'plugin.json': JSON.stringify({
        schema_version: 1,
        content_schema_version: 2,
        locale_schema_version: 1,
        default_locale: lang,
        id: slug,
        name,
        version: '0.1.0',
        description,
        kind: 'adventure',
        plugin_type: 'content-pack',
        content_profile: 'adventure-module',
        content_delivery_mode: 'catalog',
        adventure_packages: [adventureRoot],
        config_schema: 'config.schema.json',
        contributes: {},
      }, null, 2),
      'config.schema.json': JSON.stringify({ type: 'object', properties: {} }, null, 2),
      [`${adventureRoot}/manifest.json`]: JSON.stringify({
        schema_version: 1,
        adventure_id: `plugin:${slug}`,
        version: '0.1.0',
        format: 'diceframe:adventure-graph-v2',
        world_policy: 'portable',
        required_runtime: { id: 'core:dnd2024', minimum_version: 1 },
        default_locale: lang,
        supported_locales: [lang],
      }, null, 2),
      [`${adventureRoot}/adventure.json`]: JSON.stringify({
        schema_version: 2,
        kind: 'adventure',
        id: slug,
        format: 'diceframe:adventure-graph-v2',
        source_ref: `creator:${slug}`,
        automation_level: 'guided',
        name,
        summary: description,
        chapters: [],
        objectives: [],
        milestones: [],
        start_node_ids: ['start'],
        nodes: [{
          id: 'start',
          type: 'scene',
          name: t('creatorExampleOpening'),
          description: description || t('creatorExampleOpeningText'),
          transitions: [],
        }],
      }, null, 2),
      [`${adventureRoot}/content/npcs/guide.json`]: JSON.stringify({
        schema_version: 1,
        kind: 'npc',
        id: 'guide',
        source_ref: `creator:${slug}`,
        automation_level: 'guided',
        name: t('creatorExampleGuide'),
        summary: t('creatorExampleNpc'),
      }, null, 2),
      [`${adventureRoot}/locales/${lang}/guide.json`]: JSON.stringify({
        locale_schema_version: 1,
        locale: lang,
        target: { kind: 'npc', id: 'guide' },
        fields: { name: t('creatorExampleGuide'), summary: t('creatorExampleNpcOverride') },
      }, null, 2),
      'README.md': `# ${name}\n\n${description || ''}\n`,
    }
  }
  if (kind === 'rule') {
    return {
      'plugin.json': JSON.stringify({
        schema_version: 1,
        id: slug,
        name,
        version: '0.1.0',
        description,
        kind: 'rule',
        plugin_type: 'content-pack',
        config_schema: 'config.schema.json',
        capabilities: ['content.rule'],
        permissions: ['content.read', 'content.import'],
        contributes: { rules: ['content/rules/*.json'] },
      }, null, 2),
      'config.schema.json': JSON.stringify({ type: 'object', properties: {} }, null, 2),
      [`content/rules/${slug}.json`]: JSON.stringify({
        rule_id: slug,
        rule_name: name,
        description,
        dice_system: 'd20',
        combat_model: 'hp_based',
        check_mechanic: {
          dice: 'd20',
          comparison: 'roll_plus_modifier_gte_target',
          critical: { success: 20, failure: 1 },
        },
        max_check_dc: 20,
        hp_formula: '10 + CON',
        attributes: [
          { key: 'str', name: 'STR', min: 1, max: 20 },
          { key: 'dex', name: 'DEX', min: 1, max: 20 },
          { key: 'con', name: 'CON', min: 1, max: 20 },
          { key: 'int', name: 'INT', min: 1, max: 20 },
          { key: 'wis', name: 'WIS', min: 1, max: 20 },
          { key: 'cha', name: 'CHA', min: 1, max: 20 },
        ],
        skills: [],
        attribute_points: 60,
      }, null, 2),
      'README.md': `# ${name}\n\n${description || ''}\n`,
    }
  }
  if (kind === 'gameplay') {
    return {
      'plugin.json': JSON.stringify({
        schema_version: 1,
        id: slug,
        name,
        version: '0.1.0',
        description,
        kind: 'gameplay',
        plugin_type: 'content-pack',
        config_schema: 'config.schema.json',
      }, null, 2),
      'config.schema.json': JSON.stringify({ type: 'object', properties: {} }, null, 2),
      'docs/gameplay-design.md': `# ${name}\n\n${description || 'Gameplay design draft.'}\n`,
      'README.md': `# ${name}\n\n${description || ''}\n`,
    }
  }
  return {
    'plugin.json': JSON.stringify({
      schema_version: 1,
      id: slug,
      name,
      version: '0.1.0',
      description,
      kind: 'toolkit',
      plugin_type: 'tool',
      entrypoint: ['{python}', 'runtime/server.py'],
      capabilities: ['tool.roll_dice'],
      permissions: ['process.spawn', 'plugin.config', 'plugin.data', 'tool.execute'],
      config_schema: 'config.schema.json',
    }, null, 2),
    'config.schema.json': JSON.stringify({ type: 'object', properties: {} }, null, 2),
    'runtime/server.py': [
      'from __future__ import annotations',
      'from src.plugin_sdk import ToolRuntime',
      '',
      'runtime = ToolRuntime()',
      '',
      'if __name__ == "__main__":',
      '    runtime.run()',
      '',
    ].join('\n'),
    'README.md': `# ${name}\n\n${description || ''}\n`,
  }
}
