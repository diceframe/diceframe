import { describe, expect, it } from 'vitest'
import { buildProjectBlueprint } from '../blueprintNav'
import {
  buildBatchImportInjection,
  buildBatchModuleInjection,
  buildImportedCharacterInjection,
  buildImportedLorebookInjection,
  buildModuleInjection,
} from '../moduleAdders'
import { buildSampleAttributes, evaluateSampleHp, simulateRuleCheck } from '../ruleSimulator'
import { computeSceneFlowLayout, normalizeSceneNodes } from '../sceneFlowLayout'
import { applyField, descriptorFromValue, getPath } from '../schemaEngine'

describe('features/creator unified workbench engines', () => {
  it('classifies pure multi-module content as a single static content pack and mixed runtime as composite suite', () => {
    const baseFiles = [
      {
        path: 'plugin.json',
        content: JSON.stringify({
          id: 'misty-harbor',
          name: 'Misty Harbor',
          version: '1.0.0',
          description: 'An atmospheric mystery adventure with custom lore and house rules.',
          plugin_type: 'content-pack',
        }),
      },
      { path: 'manuscript/01-opening.md', content: '# Misty Harbor\n## Act 1\n### Dock Arrival\n@npc Old Perry\n' },
      { path: 'content/lorebooks/harbor.json', content: JSON.stringify({ name: 'Harbor', entries: [] }) },
      { path: 'content/rules/sanity.json', content: JSON.stringify({ rule_name: 'Sanity', dice_system: 'd20' }) },
    ]

    const pure = buildProjectBlueprint(baseFiles, { validated: true, playtested: false })
    expect(pure.suite.mode).toBe('single_content_pack')
    expect(pure.suite.detectedModules).toEqual(expect.arrayContaining(['manuscript', 'lorebook', 'rule']))
    expect(pure.stats.chapters).toBe(1)
    expect(pure.stats.scenes).toBe(1)
    expect(pure.stats.npcs).toBe(1)
    expect(pure.readinessDoneCount).toBe(4)

    const mixed = buildProjectBlueprint([
      ...baseFiles,
      { path: 'runtime/dice_helper.py', content: 'def run(args): return {"ok": True}\n' },
    ])
    expect(mixed.suite.mode).toBe('composite_suite')
    expect(mixed.suite.companionPackages).toHaveLength(1)
  })

  it('injects new modules and imported assets while wiring plugin.json contributes safely', () => {
    const existing = [
      { path: 'plugin.json', content: JSON.stringify({ id: 'demo', name: 'Demo', version: '0.1.0', plugin_type: 'content-pack', contributes: {} }) },
    ]
    const ruleInj = buildModuleInjection('rule', 'Shadow Dice', existing, 'en')
    expect(ruleInj.openPath).toBe('content/rules/shadow-dice.json')
    const updatedManifest = JSON.parse(ruleInj.files['plugin.json']!) as Record<string, unknown>
    expect((updatedManifest.contributes as Record<string, string[]>).rules).toContain('content/rules/*.json')

    const loreInj = buildImportedLorebookInjection('arkham_lore', { name: 'Arkham', entries: [{ id: 'e1' }] }, existing)
    expect(loreInj.openPath).toBe('content/lorebooks/arkhamlore.json')

    const cardInj = buildImportedCharacterInjection({ id: 'c1', character_name: 'Elena', race: 'Elf', class: 'Ranger' }, existing)
    expect(cardInj.openPath).toBe('content/characters/elena.json')

    const batchMod = buildBatchModuleInjection([
      { kind: 'chapter', title: 'ch1' },
      { kind: 'lorebook', title: 'lore1' },
      { kind: 'npc', title: 'npc1' },
      { kind: 'rule', title: 'rule1' },
    ], existing, 'zh-CN')
    expect(Object.keys(batchMod.files)).toEqual(expect.arrayContaining([
      'manuscript/01-ch1.md',
      'content/lorebooks/lore1.json',
      'content/npcs/npc1.json',
      'content/rules/rule1.json',
      'plugin.json',
    ]))
    const batchManifest = JSON.parse(batchMod.files['plugin.json']!) as { contributes: Record<string, string[]> }
    expect(batchManifest.contributes.lorebooks).toContain('content/lorebooks/*.json')
    expect(batchManifest.contributes.npcs).toContain('content/npcs/*.json')
    expect(batchManifest.contributes.rules).toContain('content/rules/*.json')

    const batchImport = buildBatchImportInjection({
      lorebooks: [{ bookId: 'b1', doc: { name: 'B1', entries: [] } }],
      characters: [{ id: 'c1', character_name: 'Elena' }, { id: 'c2', character_name: 'Elena' }],
    }, existing)
    expect(Object.keys(batchImport.files)).toEqual(expect.arrayContaining([
      'content/lorebooks/b1.json',
      'content/characters/elena.json',
      'content/characters/elena-2.json',
      'plugin.json',
    ]))
    expect(JSON.parse(batchImport.files['content/characters/elena.json']!).id).toBe('elena')
    expect(JSON.parse(batchImport.files['content/characters/elena-2.json']!).id).toBe('elena-2')

    const advFirst = buildBatchModuleInjection([{ kind: 'adventure', title: 'adventure' }], existing, 'en')
    const afterFirst = [...existing.filter(f => f.path !== 'plugin.json'), ...Object.entries(advFirst.files).map(([path, content]) => ({ path, content }))]
    const advSecond = buildBatchModuleInjection([{ kind: 'adventure', title: 'adventure' }], afterFirst, 'en')
    expect(advFirst.openPath).toBe('adventures/adventure/adventure.json')
    expect(advSecond.openPath).toBe('adventures/adventure-2/adventure.json')
    expect(JSON.parse(advSecond.files['adventures/adventure-2/adventure.json']!).id).toBe('adventure-2')
  })

  it('computes layered scene flow layout and flags unreachable scenes', () => {
    const nodes = normalizeSceneNodes({
      nodes: [
        { id: 'start', type: 'scene', name: 'Start', transitions: [{ to: 'tavern', label: 'Enter' }] },
        { id: 'tavern', type: 'encounter', name: 'Tavern', transitions: [] },
        { id: 'secret', type: 'scene', name: 'Secret Vault', transitions: [] },
      ],
    })
    const layout = computeSceneFlowLayout(nodes, ['start'])
    expect(layout.nodes).toHaveLength(3)
    expect(layout.edges).toHaveLength(1)
    expect(layout.nodes.find(n => n.node.id === 'start')?.isStart).toBe(true)
    expect(layout.nodes.find(n => n.node.id === 'secret')?.isUnreachable).toBe(true)
  })

  it('simulates rule checks and preserves unknown keys in schema engine', () => {
    const rule = {
      dice_system: 'd20',
      hp_formula: '10 + CON',
      check_mechanic: { dice: 'd20', comparison: 'roll_plus_modifier_gte_target', critical: { success: 20, failure: 1 } },
      attributes: [{ key: 'CON', name: 'Constitution', min: 14, max: 14 }],
    }
    const attrs = buildSampleAttributes(rule)
    expect(evaluateSampleHp(rule, attrs)).toBe(12)
    const crit = simulateRuleCheck(rule, 2, 15, () => 0.99)
    expect(crit.naturalRoll).toBe(20)
    expect(crit.verdict).toBe('crit_success')

    const raw = { id: 'npc_1', name: 'Perry', summary: 'Watchmaker', custom_secret_flag: 42 }
    const desc = descriptorFromValue(raw)
    expect(desc.fields.some(f => f.path === 'name')).toBe(true)
    const edited = applyField(raw, 'name', 'Old Perry')
    expect(getPath(edited, 'custom_secret_flag')).toBe(42)
  })
})
