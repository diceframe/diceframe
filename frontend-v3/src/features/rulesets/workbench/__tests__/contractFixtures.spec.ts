import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import SheetManual from '../components/SheetManual.vue'
import {
  bookmarkItems,
  buildBookPages,
  diffCountsByPage,
  issueCountsByPage,
} from '../sheetPages'
import { isWorkbenchPage, pageForRequirement, pageForSectionKind } from '../uiState'
import { useAppLocale } from '@/lib/i18n'
import type {
  CharacterPlan,
  Evaluation,
  SheetDiff,
} from '../types.gen'

interface GoldenFixture {
  schema: string
  contract_version: number
  name: string
  plan_request: { mode: string; target_level?: number | null }
  plan_response: { ok: boolean; result: CharacterPlan }
  evaluate_request: { plan_id: string; draft_revision: number }
  evaluate_response: { ok: boolean; result: Evaluation }
}

const FIXTURE_DIR = (() => {
  const candidates = [
    resolve(process.cwd(), '../tests/fixtures/character_workbench'),
    resolve(process.cwd(), 'tests/fixtures/character_workbench'),
  ]
  const found = candidates.find((candidate) => existsSync(candidate))
  if (!found) throw new Error(`character workbench fixtures not found in ${candidates.join(', ')}`)
  return `${found}/`
})()

const FIXTURE_NAMES = [
  'build_mage_l1',
  'build_fighter_l1',
  'build_manual_roll',
  'build_legacy_unverified',
  'advance_fighter_l4',
] as const

function loadFixture(name: string): GoldenFixture {
  const raw = readFileSync(`${FIXTURE_DIR}${name}.json`, 'utf8')
  return JSON.parse(raw) as GoldenFixture
}

const FIXTURES = FIXTURE_NAMES.map((name) => ({ name, fixture: loadFixture(name) }))

describe('character workbench golden fixtures (frontend side)', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('loads every golden fixture with a self-consistent plan and evaluation', () => {
    expect(FIXTURES.map((entry) => entry.fixture.name)).toEqual([...FIXTURE_NAMES])
    for (const { fixture } of FIXTURES) {
      expect(fixture.schema).toBe('diceframe.character_workbench.fixture')
      expect(fixture.contract_version).toBe(1)
      expect(fixture.plan_response.ok).toBe(true)
      expect(fixture.evaluate_response.ok).toBe(true)

      const plan = fixture.plan_response.result
      const evaluation = fixture.evaluate_response.result
      expect(plan.mode).toBe(fixture.plan_request.mode)
      expect(plan.target_level).toBe(fixture.plan_request.target_level)
      expect(plan.plan_id).toEqual(expect.any(String))
      expect(plan.projection_revision).toEqual(expect.any(String))
      expect(Array.isArray(plan.requirements)).toBe(true)
      expect(plan.requirements.length).toBeGreaterThan(0)
      for (const requirement of plan.requirements) {
        expect(typeof requirement.id).toBe('string')
        expect(typeof requirement.kind).toBe('string')
        const page = pageForRequirement(requirement)
        if (page !== null) expect(isWorkbenchPage(page)).toBe(true)
        for (const option of requirement.options ?? []) {
          expect(typeof option.ref).toBe('string')
          expect(typeof option.name).toBe('string')
        }
      }

      expect(evaluation.plan_id).toBe(plan.plan_id)
      expect(evaluation.draft_revision).toBe(fixture.evaluate_request.draft_revision)
      expect(Array.isArray(evaluation.issues)).toBe(true)
      expect(Array.isArray(evaluation.sheet.sections)).toBe(true)
      for (const section of evaluation.sheet.sections) {
        expect(typeof section.id).toBe('string')
        expect(typeof pageForSectionKind(section.kind)).toBe('string')
        expect(section.counts?.filled).toBe((section.entries ?? []).length)
        expect(section.counts?.empty).toBe((section.empty_slots ?? []).length)
      }
    }
  })

  it('feeds every golden sheet through the frontend book builders', () => {
    for (const { fixture } of FIXTURES) {
      const plan = fixture.plan_response.result
      const evaluation = fixture.evaluate_response.result
      const pages = buildBookPages(evaluation.sheet)
      expect(pages.length).toBeGreaterThan(0)
      const items = bookmarkItems(pages)
      const filled = evaluation.sheet.sections.reduce(
        (total, section) => total + (section.counts?.filled ?? 0),
        0,
      )
      const total = evaluation.sheet.sections.reduce(
        (sum, section) => sum + (section.counts?.filled ?? 0) + (section.counts?.empty ?? 0),
        0,
      )
      expect(items.reduce((sum, item) => sum + item.filled, 0)).toBe(filled)
      expect(items.reduce((sum, item) => sum + item.total, 0)).toBe(total)
      expect(items.every((item) => isWorkbenchPage(item.page))).toBe(true)

      const issueCounts = issueCountsByPage(plan, evaluation.issues ?? [])
      for (const page of Object.keys(issueCounts)) expect(isWorkbenchPage(page)).toBe(true)
    }
  })

  it('maps the advancement golden diff onto bookmarks and pages', () => {
    const advance = FIXTURES.find((entry) => entry.name === 'advance_fighter_l4')!.fixture
    const evaluation = advance.evaluate_response.result
    const diff = evaluation.diff ?? null
    expect(diff).not.toBeNull()
    const counts = diffCountsByPage(evaluation.sheet, diff)
    expect(counts.features).toEqual({ added: 1, changed: 0, removed: 0 })
    expect(counts.overview).toEqual({ added: 0, changed: 2, removed: 0 })
    const items = bookmarkItems(buildBookPages(evaluation.sheet), { diffCounts: counts })
    expect(items.find((item) => item.page === 'features')?.newCount).toBe(1)
    expect(items.find((item) => item.page === 'overview')?.newCount).toBe(0)
    expect(diffCountsByPage(evaluation.sheet, null)).toEqual({})
  })

  it('renders every golden projection through SheetManual', () => {
    for (const { fixture } of FIXTURES) {
      const evaluation = fixture.evaluate_response.result
      const pages = buildBookPages(evaluation.sheet)
      const wrapper = mount(SheetManual, {
        props: { projection: evaluation.sheet, diff: evaluation.diff ?? null },
      })
      expect(wrapper.findAll('[role="tab"]')).toHaveLength(pages.length)
      expect(wrapper.find('[data-testid="sheet-manual"]').exists()).toBe(true)
      if (fixture.name === 'advance_fighter_l4') {
        expect(
          wrapper.find('[data-testid="sheet-bookmark-features"] [data-testid="sheet-bookmark-new"]').exists(),
        ).toBe(true)
      } else {
        expect(wrapper.find('[data-testid="sheet-bookmark-new"]').exists()).toBe(false)
      }
      wrapper.unmount()
    }
  })

  it('maps issue requirement ids from golden plans onto pages', () => {
    const fixture = FIXTURES[0]!.fixture
    const plan = fixture.plan_response.result
    const firstRequirement = plan.requirements[0]!
    const page = pageForRequirement(firstRequirement)
    const counts = issueCountsByPage(plan, [
      { code: 'option_unavailable', severity: 'warning', requirement_id: firstRequirement.id },
      { code: 'unknown_requirement_issue', severity: 'error', requirement_id: 'missing' },
    ])
    if (page) expect(counts[page]).toBe(1)
    else expect(counts).toEqual({})
    const diff: SheetDiff | null = fixture.evaluate_response.result.diff ?? null
    expect(diff === null || Array.isArray(diff.entries)).toBe(true)
  })
})
