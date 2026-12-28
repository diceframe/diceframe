import { describe, expect, it } from 'vitest'
import { contentPackRegistryGuideUrl, contentPackSubmissionUrl } from '@/lib/contentPackSubmission'
import {
  buildCreatorScaffold,
  CONTENT_PACK_ID_PATTERN,
  CREATOR_SCAFFOLD_KINDS,
  creatorSlug,
  parseGithubRepository,
} from '../creatorTemplates'

describe('creatorTemplates and submission helpers', () => {
  it('generates valid plugin.json scaffolds for all 5 unified kinds', () => {
    for (const kind of CREATOR_SCAFFOLD_KINDS) {
      const files = buildCreatorScaffold(kind, 'Dragon Keep', 'Sample description', 'en')
      expect(files['plugin.json']).toBeTruthy()
      const manifest = JSON.parse(files['plugin.json'])
      expect(manifest.schema_version).toBe(1)
      expect(manifest.id).toBe('dragon-keep')
      expect(CONTENT_PACK_ID_PATTERN.test(manifest.id)).toBe(true)
      expect(manifest.name).toBe('Dragon Keep')
    }
  })

  it('builds slugs safely for ASCII and non-ASCII names', () => {
    expect(creatorSlug('Silver Spire')).toBe('silver-spire')
    expect(CONTENT_PACK_ID_PATTERN.test(creatorSlug('迷雾港'))).toBe(true)
    expect(creatorSlug('   ')).toBe('my-pack')
  })

  it('parses GitHub repo URLs and formats submission issue links', () => {
    expect(parseGithubRepository('https://github.com/alice/my-pack.git')).toEqual({
      owner: 'alice',
      repo: 'my-pack',
    })
    expect(parseGithubRepository('https://example.com/alice/my-pack')).toBeNull()
    const url = contentPackSubmissionUrl('my-pack', 'https://github.com/alice/my-pack')
    expect(url).toContain('template=add-plugin.yml')
    expect(url).toContain('plugin_id=my-pack')
    expect(url).toContain('repository=https')
  })
})

it('links the guide to the official docs and opens a blank issue template for first submissions', () => {
  expect(contentPackRegistryGuideUrl('zh-CN')).toBe('https://diceframe.com/docs/plugin-registry')
  expect(contentPackRegistryGuideUrl('ja')).toBe('https://diceframe.com/en/docs/plugin-registry')
  const submission = new URL(contentPackSubmissionUrl())
  expect(submission.searchParams.get('template')).toBe('add-plugin.yml')
  expect(submission.searchParams.has('repository')).toBe(false)
})
