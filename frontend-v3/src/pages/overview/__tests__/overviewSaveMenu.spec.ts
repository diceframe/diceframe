import { Pause, Play } from 'lucide-vue-next'
import { describe, expect, it, vi } from 'vitest'
import { buildSaveMoreItems } from '../overviewSaveMenu'

function baseOptions(paused: boolean) {
  return {
    paused,
    t: (key: string) => key,
    onPause: vi.fn(),
    onCover: vi.fn(),
    onExport: vi.fn(),
    onRestart: vi.fn(),
    onReset: vi.fn(),
    onDelete: vi.fn(),
  }
}

describe('buildSaveMoreItems', () => {
  it('builds ordered save actions with pause icon and labels when running', () => {
    const options = baseOptions(false)
    const items = buildSaveMoreItems(options)

    expect(items.map(item => item.id)).toEqual(['pause', 'cover', 'export', 'restart', 'reset', 'delete'])
    expect(items[0].label).toBe('pause')
    expect(items[0].icon).toBe(Pause)
    expect(items.map(item => item.label)).toEqual(['pause', 'changeCover', 'export', 'restartAdventure', 'reset', 'delete'])

    const last = items[items.length - 1]
    expect(last.danger).toBe(true)
    expect(last.dividerBefore).toBe(true)
  })

  it('swaps the pause action to resume with play icon when paused', () => {
    const items = buildSaveMoreItems(baseOptions(true))
    expect(items[0].label).toBe('resume')
    expect(items[0].icon).toBe(Play)
  })

  it('wires each action to its callback', () => {
    const options = baseOptions(false)
    const items = buildSaveMoreItems(options)
    for (const item of items) item.onSelect()

    expect(options.onPause).toHaveBeenCalledTimes(1)
    expect(options.onCover).toHaveBeenCalledTimes(1)
    expect(options.onExport).toHaveBeenCalledTimes(1)
    expect(options.onRestart).toHaveBeenCalledTimes(1)
    expect(options.onReset).toHaveBeenCalledTimes(1)
    expect(options.onDelete).toHaveBeenCalledTimes(1)
  })
})
