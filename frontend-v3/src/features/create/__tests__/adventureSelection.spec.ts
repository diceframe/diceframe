import { describe, expect, it, vi } from 'vitest'
import { effectScope, ref } from 'vue'
import type { RuleSummary, WorldSummary } from '@/api/types'
import {
  NARRATIVE_RUNTIME_ID,
  adventureIdentity,
  adventureKey,
  adventureMatchesRule,
  launchTargetFromQuery,
  parseAdventureKey,
  resolveLaunchTarget,
  useAdventureSelection,
  type AdventureSummary,
} from '../adventureSelection'

const sampleRule: RuleSummary = {
  rule_id: 'dnd2024_srd',
  rule_name: '5E 2024',
  ruleset_runtime: {
    id: 'core:dnd2024',
    capabilities: { adventure_formats: ['diceframe:adventure-graph-v2'] },
  } as unknown as RuleSummary['ruleset_runtime'],
}

const sampleBuiltinAdv: AdventureSummary = {
  adventure_id: 'lost_mine',
  name: 'Lost Mine',
  source_kind: 'builtin',
  source_id: '',
  format: 'diceframe:adventure-graph-v2',
  world_policy: 'fixed',
  recommended_world_id: 'faerun',
  compatibility: 'compatible',
  required_runtime: { id: NARRATIVE_RUNTIME_ID, minimum_version: 1 },
}

const samplePluginAdv: AdventureSummary = {
  adventure_id: 'lost_mine',
  name: 'Plugin Lost Mine',
  source_kind: 'plugin',
  source_id: 'mod_alpha',
  format: 'diceframe:adventure-graph-v2',
  world_policy: 'recommended',
  recommended_world_id: 'missing_world',
  compatibility: 'compatible',
  required_runtime: { id: NARRATIVE_RUNTIME_ID, minimum_version: 1 },
}

describe('features/create/adventureSelection', () => {
  it('encodes and parses composite adventure keys preserving source identity', () => {
    const k1 = adventureKey(sampleBuiltinAdv)
    const k2 = adventureKey(samplePluginAdv)
    expect(k1).not.toBe(k2)
    expect(parseAdventureKey(k1)).toEqual({ source_kind: 'builtin', source_id: '', adventure_id: 'lost_mine' })
    expect(parseAdventureKey(k2)).toEqual({ source_kind: 'plugin', source_id: 'mod_alpha', adventure_id: 'lost_mine' })
    expect(adventureIdentity(samplePluginAdv)).toEqual({ source_kind: 'plugin', source_id: 'mod_alpha', adventure_id: 'lost_mine' })
    expect(parseAdventureKey('bad-json')).toBeNull()
  })

  it('resolves launch targets with strict source isolation', () => {
    const items = [sampleBuiltinAdv, samplePluginAdv]
    expect(resolveLaunchTarget(items, { adventure_id: 'lost_mine', source_kind: 'plugin', source_id: 'mod_alpha' })).toEqual([samplePluginAdv])
    expect(resolveLaunchTarget(items, { adventure_id: 'lost_mine', module_id: 'mod_alpha' })).toEqual([samplePluginAdv])
    // Source-less legacy link ignores plugin packages
    expect(resolveLaunchTarget(items, { adventure_id: 'lost_mine' })).toEqual([sampleBuiltinAdv])
    expect(launchTargetFromQuery({ adventure_id: 'lost_mine', source_kind: 'user', source_id: '' })).toEqual({
      adventure_id: 'lost_mine',
      source_kind: 'user',
      source_id: '',
    })
  })

  it('restricts adventures that declare required_rule_id to that rule', () => {
    const locked: AdventureSummary = {
      ...sampleBuiltinAdv,
      adventure_id: 'gal_sample',
      required_rule_id: 'gal_narrative',
      required_rule_name: 'GAL Narrative',
    }
    const galRule: RuleSummary = {
      rule_id: 'gal_narrative',
      rule_name: 'GAL Narrative',
      ruleset_runtime: {
        id: 'core:legacy',
        capabilities: { adventure_formats: ['diceframe:adventure-graph-v2'] },
      } as unknown as RuleSummary['ruleset_runtime'],
    }
    expect(adventureMatchesRule(locked, sampleRule)).toBe(false)
    expect(adventureMatchesRule(locked, galRule)).toBe(true)
  })

  it('checks rule compatibility and validates fixed world availability in composable', async () => {
    expect(adventureMatchesRule(sampleBuiltinAdv, sampleRule)).toBe(true)

    const request = vi.fn(async () => ({
      ok: true,
      adventures: [sampleBuiltinAdv, samplePluginAdv],
    }))

    const scope = effectScope()
    await scope.run(async () => {
      const rule = ref('dnd2024_srd')
      const world = ref('other_world')
      const language = ref('zh-CN')
      const active = ref(true)
      const supported = ref(true)
      const worlds = ref<WorldSummary[]>([{ id: 'faerun', world_id: 'faerun', name: 'Faerun' }])

      const sel = useAdventureSelection({
        rule,
        world,
        language,
        active,
        supported,
        worlds,
        request: request as unknown as typeof import('@/api/client').api,
      })

      await sel.selectAdventure(adventureKey(sampleBuiltinAdv), [sampleRule])
      expect(world.value).toBe('faerun')
      expect(sel.ready.value).toBe(true)
      expect(sel.bindingPayload.value).toEqual({
        adventure_id: 'lost_mine',
        adventure_source_kind: 'builtin',
        adventure_source_id: '',
      })

      // If fixed world is uninstalled, issue reports adventureWorldMissing
      worlds.value = []
      expect(sel.requiredWorldMissing.value).toBe(true)
      expect(sel.issue.value).toBe('adventureWorldMissing')
      expect(sel.ready.value).toBe(false)
    })
    scope.stop()
  })
})
