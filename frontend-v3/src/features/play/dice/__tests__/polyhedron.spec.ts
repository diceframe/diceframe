import { describe, expect, it } from 'vitest'
import { polyGeometryForSides } from '../polyhedron'

describe('polyGeometryForSides', () => {
  it('returns distinct 6-shade faceted geometry for standard tabletop polyhedra', () => {
    const d4 = polyGeometryForSides(4)
    const d6 = polyGeometryForSides(6)
    const d8 = polyGeometryForSides(8)
    const d10 = polyGeometryForSides(10)
    const d12 = polyGeometryForSides(12)
    const d20 = polyGeometryForSides(20)
    const d100 = polyGeometryForSides(100)

    expect(d4.facets).toHaveLength(3)
    expect(d6.facets).toHaveLength(4)
    expect(d8.facets).toHaveLength(6)
    expect(d10.facets).toHaveLength(9)
    expect(d12.facets).toHaveLength(6)
    expect(d20.facets).toHaveLength(10)
    expect(d100).toEqual(d10)

    for (const geo of [d4, d6, d8, d10, d12, d20]) {
      expect(geo.outline.length).toBeGreaterThan(0)
      expect(geo.ridges.length).toBeGreaterThan(0)
      expect(geo.numberTop).toBeGreaterThan(10)
    }
  })

  it('falls back to d20 geometry for custom or unknown die sizes', () => {
    expect(polyGeometryForSides(37)).toEqual(polyGeometryForSides(20))
  })
})
