import { describe, expect, it } from 'vitest'
import { aimDegrees } from '../src/features/rulesets/dnd2024/combat/hud/spellAim'
import { areaOverlay, turnedApex } from '../src/features/rulesets/dnd2024/combat/hud/battleView'
import type { BattleToken } from '../src/features/rulesets/dnd2024/combat/hud/battleView'

function casterToken(x: number, y: number, w = 1, h = 1): BattleToken {
  return {
    id: 'player:hero', name: 'hero', side: 'ally', hp: 10, maxHp: 10, hpRatio: 1,
    tempHp: 0, conditions: [], coord: { x, y }, isCurrent: true, isDefeated: false,
    isDying: false, isOwn: true, footprint: { w, h }, zoneIds: [],
  }
}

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

/**
 * S0-GEO6: the overlay starts where the server starts.
 *
 * The apex is no longer the footprint centre. If the panel kept drawing from the
 * centre, the picture and the settlement would differ by 3 cells on a straight
 * aim and 5 on a diagonal -- the overlay would promise a cell the cast does not
 * reach, and hide one it does. These cases mirror `apex.turn_origin`: the
 * clear apex closest to the aim, midpoints for the axes and corners for the
 * diagonals.
 */
describe('the apex a turned area opens from', () => {
  it('picks the edge midpoint for a straight aim', () => {
    const token = casterToken(4, 4)

    expect(turnedApex(token, 'cone', 15, 5, { degrees: 0 })).toEqual({ x: 5, y: 4.5 })
    expect(turnedApex(token, 'cone', 15, 5, { degrees: 90 })).toEqual({ x: 4.5, y: 5 })
    expect(turnedApex(token, 'cone', 15, 5, { degrees: 180 })).toEqual({ x: 4, y: 4.5 })
    expect(turnedApex(token, 'cone', 15, 5, { degrees: 270 })).toEqual({ x: 4.5, y: 4 })
  })

  it('picks the corner for a diagonal aim', () => {
    const token = casterToken(4, 4)

    expect(turnedApex(token, 'cone', 15, 5, { degrees: 45 })).toEqual({ x: 5, y: 5 })
    expect(turnedApex(token, 'cone', 15, 5, { degrees: 225 })).toEqual({ x: 4, y: 4 })
  })

  it('opens from the boundary point closest to the aim, at any angle', () => {
    // 顶点一定落在 footprint 边界上，且方位偏离瞄准方向不超过八点方位格的上限
    // 22.5°——服务端的 `turn_origin` 用的是同一条准则（全角度实测 11.2° 均值）。
    const token = casterToken(4, 4)
    for (let degrees = 0; degrees < 360; degrees += 15) {
      const apex = turnedApex(token, 'cone', 15, 5, { degrees })
      expect(apex).not.toBeNull()
      const onEdge = apex!.x === 4 || apex!.x === 5 || apex!.y === 4 || apex!.y === 5
      expect(onEdge).toBe(true)
      const bearing = (Math.atan2(apex!.y - 4.5, apex!.x - 4.5) * 180) / Math.PI
      const drift = Math.abs(((bearing - degrees + 540) % 360) - 180)
      expect(drift).toBeLessThanOrEqual(22.5)
    }
  })

  it('breaks an exact tie the same way the server does', () => {
    // 22.5° / 337.5° 恰好落在边中点与角的正中间（各偏 22.5°）。服务端的
    // `apex.TIE_EPSILON_RAD` 让表序第一个（边中点）胜出；这里必须给同一个点，
    // 否则同一局面预览画半格、结算跳半格——正是本片要消掉的那类分歧。
    const token = casterToken(4, 4)

    expect(turnedApex(token, 'cone', 15, 5, { degrees: 22.5 })).toEqual({ x: 5, y: 4.5 })
    expect(turnedApex(token, 'cone', 15, 5, { degrees: 337.5 })).toEqual({ x: 5, y: 4.5 })
    expect(turnedApex(token, 'cone', 15, 5, { degrees: 112.5 })).toEqual({ x: 4.5, y: 5 })
    expect(turnedApex(token, 'cone', 15, 5, { degrees: 292.5 })).toEqual({ x: 4.5, y: 4 })
  })

  it('keeps a face cube on the footprint centre', () => {
    // 贴面立方的顶点是"哪个面"，不是点；服务端也仍从中心推导。
    const token = casterToken(4, 4)

    expect(turnedApex(token, 'cube', 15, 5, { degrees: 0, originMode: 'face' }))
      .toEqual({ x: 4.5, y: 4.5 })
  })

  it('has no apex in theater, where there is no footprint to open from', () => {
    const token = { ...casterToken(0, 0), coord: { x: 0 }, footprint: undefined }
    const theater = { ...token, footprint: undefined } as BattleToken

    expect(turnedApex(theater, 'cone', 15, 5, { degrees: 0 })).toBeNull()
  })
})
