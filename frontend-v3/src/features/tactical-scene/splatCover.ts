import { type ProceduralWallSegment } from './proceduralMapSpec'

export function coverRuns(walls: ProceduralWallSegment[], size: number) {
  const low = walls.filter(w => w.kind === 'low')
  const remaining = new Set(low)
  const runs: ProceduralWallSegment[] = []
  const length = (w: ProceduralWallSegment) => Math.hypot(w.x1 - w.x0, w.y1 - w.y0)
  for (const a of low.sort((a, b) => length(b) - length(a))) {
    if (!remaining.has(a)) continue
    const dx = a.x0 === a.x1 ? size : 0
    const dy = a.y0 === a.y1 ? size : 0
    const b = low.find(w => remaining.has(w) && w !== a &&
      w.x0 === a.x0 + dx && w.x1 === a.x1 + dx && w.y0 === a.y0 + dy && w.y1 === a.y1 + dy)
    if (!b) continue
    remaining.delete(a)
    remaining.delete(b)
    for (const cap of remaining) {
      if ((cap.x0 === a.x0 && cap.y0 === a.y0 && cap.x1 === b.x0 && cap.y1 === b.y0)
        || (cap.x0 === a.x1 && cap.y0 === a.y1 && cap.x1 === b.x1 && cap.y1 === b.y1)) {
        remaining.delete(cap)
      }
    }
    runs.push({ kind: 'low', x0: a.x0 + dx / 2, y0: a.y0 + dy / 2, x1: a.x1 + dx / 2, y1: a.y1 + dy / 2 })
  }
  return [...runs, ...remaining, ...walls.filter(w => w.kind === 'door')]
}
