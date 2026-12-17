/**
 * High-performance binary-heap A* PathfindingManager ported from MIT WorldX.
 * Runs cleanly on 344x192 (8px) grids in <3ms with:
 * - EDGE_COST = 3 wall repulsion (characters walk naturally down street centers)
 * - WorldX rebalanceStaircases (eliminates 4-way diagonal zigzag jitter)
 * - WorldX simplifyOrthogonalShortcuts (long crisp L-shaped straight corridors)
 */

import type { MapManager } from './MapManager'

interface GridPt {
  gx: number
  gy: number
}

type StepAxis = 'h' | 'v'
const STAIRCASE_BATCH_SIZE = 2
const MIN_STAIRCASE_STEPS = 4

class MinHeap {
  private nodes: number[] = []
  private keys: number[] = []

  get size(): number {
    return this.nodes.length
  }

  push(node: number, key: number): void {
    let i = this.nodes.length
    this.nodes.push(node)
    this.keys.push(key)
    while (i > 0) {
      const p = (i - 1) >> 1
      if (this.keys[p] <= key) break
      this.nodes[i] = this.nodes[p]
      this.keys[i] = this.keys[p]
      i = p
    }
    this.nodes[i] = node
    this.keys[i] = key
  }

  pop(): number {
    const top = this.nodes[0]
    const lastNode = this.nodes.pop()!
    const lastKey = this.keys.pop()!
    if (this.nodes.length > 0) {
      let i = 0
      const len = this.nodes.length
      while (true) {
        let smallest = i
        const l = (i << 1) + 1
        const r = l + 1
        if (l < len && this.keys[l] < lastKey && (smallest === i || this.keys[l] < this.keys[smallest])) {
          smallest = l
        }
        if (r < len && this.keys[r] < (smallest === i ? lastKey : this.keys[smallest])) {
          smallest = r
        }
        if (smallest === i) break
        this.nodes[i] = this.nodes[smallest]
        this.keys[i] = this.keys[smallest]
        i = smallest
      }
      this.nodes[i] = lastNode
      this.keys[i] = lastKey
    }
    return top
  }
}

export class PathfindingManager {
  private map: MapManager

  constructor(map: MapManager) {
    this.map = map
  }

  findPath(fromX: number, fromY: number, toX: number, toY: number): Array<{ x: number; y: number }> | null {
    const w = this.map.gridWidth
    const h = this.map.gridHeight
    const total = w * h
    if (total === 0) return null

    const rawFrom = this.map.pixelToGrid(fromX, fromY)
    const rawTo = this.map.pixelToGrid(toX, toY)
    const start = this.map.isWalkable(rawFrom.gx, rawFrom.gy)
      ? rawFrom
      : this.map.findNearestWalkable(rawFrom.gx, rawFrom.gy, 20)
    const goal = this.map.isWalkable(rawTo.gx, rawTo.gy)
      ? rawTo
      : this.map.findNearestWalkable(rawTo.gx, rawTo.gy, 20)
    if (!start || !goal) return null
    if (start.gx === goal.gx && start.gy === goal.gy) {
      return [this.map.gridToPixel(goal.gx, goal.gy)]
    }

    const gScore = new Float32Array(total)
    gScore.fill(1e9)
    const cameFrom = new Int32Array(total)
    cameFrom.fill(-1)
    const closed = new Uint8Array(total)

    const startIdx = start.gy * w + start.gx
    const goalIdx = goal.gy * w + goal.gx
    gScore[startIdx] = 0

    const heap = new MinHeap()
    heap.push(startIdx, Math.abs(goal.gx - start.gx) + Math.abs(goal.gy - start.gy))

    const edge = this.map.edgePenalty
    const collision = this.map.collision
    const dirs: ReadonlyArray<[number, number]> = [
      [1, 0],
      [-1, 0],
      [0, 1],
      [0, -1],
    ]

    let iterations = 0
    const maxIterations = 28000

    while (heap.size > 0 && iterations++ < maxIterations) {
      const cur = heap.pop()
      if (cur === goalIdx) break
      if (closed[cur]) continue
      closed[cur] = 1

      const cx = cur % w
      const cy = (cur - cx) / w
      const baseG = gScore[cur]

      for (const [dx, dy] of dirs) {
        const nx = cx + dx
        const ny = cy + dy
        if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue
        const nIdx = ny * w + nx
        if (closed[nIdx] || collision[nIdx] !== 0) continue

        const stepCost = 1 + (nIdx === goalIdx ? 0 : edge[nIdx])
        const nextG = baseG + stepCost
        if (nextG < gScore[nIdx]) {
          gScore[nIdx] = nextG
          cameFrom[nIdx] = cur
          const hCost = Math.abs(goal.gx - nx) + Math.abs(goal.gy - ny)
          heap.push(nIdx, nextG + hCost)
        }
      }
    }

    if (cameFrom[goalIdx] === -1) return null

    const rawPath: GridPt[] = []
    let cur = goalIdx
    while (cur !== -1) {
      const gx = cur % w
      const gy = (cur - gx) / w
      rawPath.push({ gx, gy })
      if (cur === startIdx) break
      cur = cameFrom[cur]
    }
    rawPath.reverse()

    const rebalanced = this.rebalanceStaircases(rawPath)
    const simplified = this.simplifyOrthogonalShortcuts(rebalanced)
    return simplified.slice(1).map((p) => this.map.gridToPixel(p.gx, p.gy))
  }

  private rebalanceStaircases(path: GridPt[]): GridPt[] {
    if (path.length <= 2) return path
    const out: GridPt[] = [path[0]]
    let i = 0
    while (i < path.length - 1) {
      const runEnd = this.findStaircaseRunEnd(path, i)
      if (runEnd !== null) {
        const reshaped = this.reshapeStaircaseRun(path.slice(i, runEnd + 1))
        if (reshaped) {
          out.push(...reshaped.slice(1))
          i = runEnd
          continue
        }
      }
      out.push(path[i + 1])
      i++
    }
    return out
  }

  private simplifyOrthogonalShortcuts(path: GridPt[]): GridPt[] {
    if (path.length <= 2) return this.collapsePath(path)
    const out: GridPt[] = [path[0]]
    let i = 0
    while (i < path.length - 1) {
      const pref = this.getStep(path[i], path[i + 1])?.axis ?? null
      let bestTarget = -1
      let bestPts: GridPt[] | null = null
      const maxLook = Math.min(path.length - 1, i + 45)
      for (let j = maxLook; j > i + 1; j--) {
        const cand = this.buildOrthogonalShortcut(path[i], path[j], pref)
        if (cand) {
          bestTarget = j
          bestPts = cand
          break
        }
      }
      if (bestPts && bestTarget > i) {
        out.push(...bestPts.slice(1))
        i = bestTarget
      } else {
        out.push(path[i + 1])
        i++
      }
    }
    return this.collapsePath(out)
  }

  private buildOrthogonalShortcut(from: GridPt, to: GridPt, pref: StepAxis | null): GridPt[] | null {
    if (from.gx === to.gx && from.gy === to.gy) return [from]
    if ((from.gx === to.gx || from.gy === to.gy) && this.isCorridorClear(from, to)) {
      return [from, to]
    }
    const c1: GridPt = { gx: to.gx, gy: from.gy }
    const c2: GridPt = { gx: from.gx, gy: to.gy }
    const ok1 = this.isCorridorClear(from, c1) && this.isCorridorClear(c1, to)
    const ok2 = this.isCorridorClear(from, c2) && this.isCorridorClear(c2, to)
    if (ok1 && ok2) return pref === 'v' ? [from, c2, to] : [from, c1, to]
    if (ok1) return [from, c1, to]
    if (ok2) return [from, c2, to]
    return null
  }

  private isCorridorClear(from: GridPt, to: GridPt): boolean {
    if (from.gx !== to.gx && from.gy !== to.gy) return false
    const sx = Math.sign(to.gx - from.gx)
    const sy = Math.sign(to.gy - from.gy)
    const steps = Math.max(Math.abs(to.gx - from.gx), Math.abs(to.gy - from.gy))
    for (let i = 0; i <= steps; i++) {
      if (!this.map.isWalkable(from.gx + sx * i, from.gy + sy * i)) return false
    }
    return true
  }

  private collapsePath(path: GridPt[]): GridPt[] {
    if (path.length <= 2) return path
    const dedup: GridPt[] = []
    for (const p of path) {
      const last = dedup[dedup.length - 1]
      if (!last || last.gx !== p.gx || last.gy !== p.gy) dedup.push(p)
    }
    if (dedup.length <= 2) return dedup
    const reduced: GridPt[] = [dedup[0]]
    for (let i = 1; i < dedup.length - 1; i++) {
      const prev = reduced[reduced.length - 1]
      const cur = dedup[i]
      const next = dedup[i + 1]
      const dx1 = Math.sign(cur.gx - prev.gx)
      const dy1 = Math.sign(cur.gy - prev.gy)
      const dx2 = Math.sign(next.gx - cur.gx)
      const dy2 = Math.sign(next.gy - cur.gy)
      if (dx1 === dx2 && dy1 === dy2) continue
      reduced.push(cur)
    }
    reduced.push(dedup[dedup.length - 1])
    return reduced
  }

  private getStep(a: GridPt, b: GridPt): { axis: StepAxis; sign: number } | null {
    const dx = b.gx - a.gx
    const dy = b.gy - a.gy
    if (Math.abs(dx) + Math.abs(dy) !== 1) return null
    return dx !== 0 ? { axis: 'h', sign: Math.sign(dx) } : { axis: 'v', sign: Math.sign(dy) }
  }

  private findStaircaseRunEnd(path: GridPt[], startIdx: number): number | null {
    if (startIdx >= path.length - MIN_STAIRCASE_STEPS) return null
    let prevAxis: StepAxis | null = null
    let hSign = 0
    let vSign = 0
    let count = 0
    let endIdx = startIdx
    for (let i = startIdx; i < path.length - 1; i++) {
      const st = this.getStep(path[i], path[i + 1])
      if (!st || (prevAxis && st.axis === prevAxis)) break
      if (st.axis === 'h') {
        if (hSign !== 0 && st.sign !== hSign) break
        hSign = st.sign
      } else {
        if (vSign !== 0 && st.sign !== vSign) break
        vSign = st.sign
      }
      prevAxis = st.axis
      count++
      endIdx = i + 1
    }
    return count >= MIN_STAIRCASE_STEPS ? endIdx : null
  }

  private reshapeStaircaseRun(run: GridPt[]): GridPt[] | null {
    const first = this.getStep(run[0], run[1])
    if (!first) return null
    const start = run[0]
    const end = run[run.length - 1]
    const hSign = Math.sign(end.gx - start.gx)
    const vSign = Math.sign(end.gy - start.gy)
    let remH = Math.abs(end.gx - start.gx)
    let remV = Math.abs(end.gy - start.gy)
    let axis: StepAxis = first.axis
    let cur = { ...start }
    const out: GridPt[] = [{ ...start }]

    while (remH > 0 || remV > 0) {
      if (axis === 'h' && remH === 0) axis = 'v'
      else if (axis === 'v' && remV === 0) axis = 'h'
      const rem = axis === 'h' ? remH : remV
      if (rem === 0) break
      const dir = axis === 'h' ? hSign : vSign
      let batch = Math.min(STAIRCASE_BATCH_SIZE, rem)
      let ok = false
      while (batch >= 1 && !ok) {
        const tmp: GridPt[] = []
        let next = { ...cur }
        for (let k = 0; k < batch; k++) {
          next = axis === 'h' ? { gx: next.gx + dir, gy: next.gy } : { gx: next.gx, gy: next.gy + dir }
          if (!this.map.isWalkable(next.gx, next.gy)) {
            tmp.length = 0
            break
          }
          tmp.push(next)
        }
        if (tmp.length === batch) {
          out.push(...tmp)
          cur = tmp[tmp.length - 1]
          if (axis === 'h') remH -= batch
          else remV -= batch
          ok = true
        } else {
          batch--
        }
      }
      if (!ok) return null
      axis = axis === 'h' ? 'v' : 'h'
    }
    return cur.gx === end.gx && cur.gy === end.gy ? out : null
  }
}
