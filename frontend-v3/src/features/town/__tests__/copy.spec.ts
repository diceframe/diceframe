import { describe, expect, it } from 'vitest'
import { getTownCopy } from '../copy'

const TOP_LEVEL_KEYS = ['brandTitle', 'fishHintTag', 'wizardTitle', 'hudCollapse', 'tools', 'brushes', 'dialoguePlaceholder', 'v2', 'v4']
const V2_KEYS = ['playSim', 'spritePromptBuilder']
const V4_KEYS = [
  'themeLabel',
  'motiveKeys',
  'endingModalTitle',
  'wizardRuleSystems',
  'forgeTitle',
  'openingAtmospheres',
  'castRosterTitle',
  'coreBeliefsTitle',
  'scenarioKindLabel',
  'socialAppointToast',
  'forgePropKinds',
  'wizardForgeOptionalBanner',
  'mapModeLabel',
  'formatScenarioBeat',
  'hd2dTopologyLabel',
  'battleRoyaleLogLabels',
  'hd2dForgeTitle',
  'hd2dForgePropCatCraft',
]

function shapeOf(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(shapeOf)
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, shapeOf(v)]))
  }
  return typeof value
}

describe('town copy module', () => {
  const zh = getTownCopy('zh-CN')
  const en = getTownCopy('en')

  it('keeps the public dictionary shape identical across locales', () => {
    expect(Object.keys(zh)).toHaveLength(214)
    expect(Object.keys(zh.v2)).toHaveLength(109)
    expect(Object.keys(zh.v4)).toHaveLength(416)
    expect(Object.keys(zh)).toEqual(Object.keys(en))
    expect(Object.keys(zh.v2)).toEqual(Object.keys(en.v2))
    expect(Object.keys(zh.v4)).toEqual(Object.keys(en.v4))
    expect(shapeOf(zh)).toEqual(shapeOf(en))
  })

  it('composes every split domain part into both locales', () => {
    for (const key of TOP_LEVEL_KEYS) {
      expect(zh).toHaveProperty(key)
      expect(en).toHaveProperty(key)
    }
    for (const key of V2_KEYS) {
      expect(zh.v2).toHaveProperty(key)
      expect(en.v2).toHaveProperty(key)
    }
    for (const key of V4_KEYS) {
      expect(zh.v4).toHaveProperty(key)
      expect(en.v4).toHaveProperty(key)
    }
    expect(typeof zh.questCompletedToast('小镇', 12)).toBe('string')
    expect(en.v4.hd2dRotateHint(90)).toContain('90')
  })
})
