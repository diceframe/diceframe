import { describe, expect, it } from 'vitest'
import { aimDegrees } from '../src/features/rulesets/dnd2024/combat/hud/spellAim'
import { areaOverlay } from '../src/features/rulesets/dnd2024/combat/hud/battleView'

/**
 * S0-GEO5: a turned area is aimed, not placed.
 *
 * Two things are pinned here. The angle is degrees on the board's own axes (x
 * right, y down), because that is the unit the intent carries and the axes the
 * engine measures in. The template is a polygon built from the same three
 * formulas `spatial._rotated_shape` uses, and it draws *nothing* when the angle
 * is missing -- a template for a cast that cannot be sent is a lie about what
 * the panel can do.
 */

describe('aiming a turned area', () => {
  const caster = { x: 1.5, y: 1.5 }

  it('measures degrees from the caster to the aim on the board axes', () => {
    expect(aimDegrees(caster, { x: 5.5, y: 1.5 })).toBe(0)
    expect(aimDegrees(caster, { x: 1.5, y: 5.5 })).toBe(90)
    expect(aimDegrees(caster, { x: 5.5, y: 5.5 })).toBe(45)
    expect(aimDegrees(caster, { x: 0.5, y: 0.5 })).toBe(-135)
  })

  it('gives no angle when the aim is the caster itself or is missing', () => {
    // 瞄准自己量不出方向；没有两个点就没有角度。调用方此时不得提交、不得预览。
    expect(aimDegrees(caster, { x: 1.5, y: 1.5 })).toBeNull()
    expect(aimDegrees(null, { x: 5.5, y: 1.5 })).toBeNull()
    expect(aimDegrees(caster, null)).toBeNull()
  })
})

describe('turned templates', () => {
  const origin = { x: 1.5, y: 1.5 }

  it('draws a cone as a triangle opening 53 degrees wide', () => {
    const overlay = areaOverlay('cone', 15, origin, 5, { degrees: 0 })
    expect(overlay?.kind).toBe('polygon')
    if (overlay?.kind !== 'polygon') return
    expect(overlay.points).toHaveLength(3)
    // 顶点就是源点，长度 15 尺 = 3 格，半角 atan(0.5) ≈ 26.57°。
    expect(overlay.points[0]).toEqual(origin)
    expect(overlay.points[1].x).toBeCloseTo(origin.x + 3 * Math.cos(-Math.atan(0.5)))
    expect(overlay.points[2].y).toBeCloseTo(origin.y + 3 * Math.sin(Math.atan(0.5)))
  })

  it('draws a line as a strip of its own width', () => {
    const overlay = areaOverlay('line', 0, origin, 5, {
      degrees: 0, lengthFt: 30, widthFt: 5,
    })
    expect(overlay?.kind).toBe('polygon')
    if (overlay?.kind !== 'polygon') return
    expect(overlay.points).toHaveLength(4)
    // 6 格长、1 格宽，从源点出发朝 +x。
    expect(Math.max(...overlay.points.map(point => point.x))).toBeCloseTo(origin.x + 6)
    expect(Math.min(...overlay.points.map(point => point.y))).toBeCloseTo(origin.y - 0.5)
  })

  it('draws a face cube from the caster instead of centring it', () => {
    const overlay = areaOverlay('cube', 15, origin, 5, { degrees: 0, originMode: 'face' })
    expect(overlay?.kind).toBe('polygon')
    if (overlay?.kind !== 'polygon') return
    // 贴面：一条边贴着你，立方朝 +x 展开 3 格，所以最左与最右差 3 格。
    const xs = overlay.points.map(point => point.x)
    expect(Math.max(...xs) - Math.min(...xs)).toBeCloseTo(3)
  })

  it('draws nothing without the numbers the shape needs', () => {
    // 一个画得出来、却发不出去的区域比不画更糟。
    expect(areaOverlay('cone', 15, origin, 5, { degrees: null })).toBeNull()
    expect(areaOverlay('line', 0, origin, 5, { degrees: 0, lengthFt: 30 })).toBeNull()
    expect(areaOverlay('cone', 15, origin, 5, null)).toBeNull()
  })
})
