// Local illustrative kinematics only. No hardware interface, dynamics or collision solver.
// Units: millimetres, radians, milliseconds. Z up. TCP = grip centre.
export const TABLE = Object.freeze({ width: 900, depth: 600, blockSide: 40 })
export const ARM = Object.freeze({ baseX: 100, baseY: 300, l1: 280, l2: 220, minR: 80, maxR: 490 })
export const GANTRY = Object.freeze({ minX: 160, maxX: 820, minY: 60, maxY: 540 })
export const HOME = Object.freeze([320, 300, 170])
export const STAGES = Object.freeze(['Approach', 'Lower', 'Grasp', 'Lift', 'Transfer', 'Descend', 'Release', 'Retract'])
export const DURATION_MS = 7200
export const makeTask = (x = 300, y = 160) => ({
  operation: 'pickAndPlace', units: 'mm', pick: [x, y, 20], place: [480, 400, 20], clearanceZ: 140
})

const clamp = (n, low, high) => Math.max(low, Math.min(high, n))
const finitePose = p => Array.isArray(p) && p.length === 3 && [0,1,2].every(i => Number.isFinite(p[i]))
const fail = message => ({ ok: false, message })
const lerp = (a, b, t) => a + (b - a) * t
const blend = (a, b, t) => a.map((v, i) => lerp(v, b[i], t))

export function solve(robot, point) {
  if (!finitePose(point)) return null
  const [x, y, z] = point
  if (z < 20 || z > 180) return null
  if (robot === 'gantry') {
    const { minX, maxX, minY, maxY } = GANTRY
    if (x < minX || x > maxX || y < minY || y > maxY) return null
    return { x, y, z }
  }
  if (robot !== 'scara') return null
  const { baseX, baseY, l1, l2, minR, maxR } = ARM
  const dx = x - baseX, dy = y - baseY
  const radius = Math.hypot(dx, dy)
  if (radius < minR || radius > maxR) return null
  const cosine = (radius * radius - l1 * l1 - l2 * l2) / (2 * l1 * l2)
  const elbow = Math.acos(clamp(cosine, -1, 1))
  const shoulder = Math.atan2(dy, dx) - Math.atan2(l2 * Math.sin(elbow), l1 + l2 * Math.cos(elbow))
  return { shoulder, elbow, wrist: -shoulder - elbow, z }
}

export function plan(robot, task = makeTask()) {
  if (!['scara', 'gantry'].includes(robot)) return fail('Select SCARA or Gantry.')
  if (task?.operation !== 'pickAndPlace' || task.units !== 'mm' ||
      !finitePose(task.pick) || !finitePose(task.place) || task.clearanceZ !== 140 ||
      task.place.some((value, i) => value !== [480, 400, 20][i])) {
    return fail('Restore the demo task with Reset.')
  }
  const [x, y, z] = task.pick
  if (x < 220 || x > 780 || y < 100 || y > 500 || z !== 20) {
    return fail('Move the block inside the marked work area.')
  }
  if (Math.hypot(x - task.place[0], y - task.place[1]) < 80) {
    return fail('Move the block clear of the drop zone.')
  }
  const pick = [...task.pick], place = [...task.place]
  const abovePick = [x, y, task.clearanceZ]
  const abovePlace = [place[0], place[1], task.clearanceZ]
  const poses = [[...HOME], abovePick, pick, pick, abovePick, abovePlace, place, place, abovePlace]
  // Every allowed segment has x >= 220, so it cannot cross the arm's 80 mm inner limit.
  // The outer circle, vertical bounds and gantry box are convex. Endpoints suffice here.
  if (poses.some(point => !solve(robot, point))) {
    return fail(robot === 'scara'
      ? 'Outside the arm’s reach. Move the block closer or switch to Gantry.'
      : 'Outside the gantry workspace. Move the block closer.')
  }
  const durations = [1200, 800, 500, 800, 1700, 800, 500, 900]
  const gaps = [70, 70, 70, 40, 40, 40, 40, 70, 70]
  let end = 0
  const segments = durations.map((duration, i) => {
    const start = end
    end += duration
    return { start, end, label: STAGES[i], from: poses[i], to: poses[i+1], gap0: gaps[i], gap1: gaps[i+1] }
  })
  return { ok: true, robot, pick, place, segments, duration: end }
}

export function sample(path, elapsedMs) {
  if (!path?.ok || !Number.isFinite(elapsedMs)) throw new TypeError('Expected a valid plan and time.')
  const time = clamp(elapsedMs, 0, path.duration)
  const index = path.segments.findIndex(s => time < s.end)
  const done = index === -1
  const i = done ? path.segments.length - 1 : index
  const s = path.segments[i]
  const u = (time - s.start) / (s.end - s.start)
  const ease = u * u * (3 - 2 * u)
  const tcp = blend(s.from, s.to, ease)
  const attached = i >= 3 && i <= 5
  return {
    time, done, stage: done ? 'Complete' : s.label, tcp, joints: solve(path.robot, tcp),
    jawGap: lerp(s.gap0, s.gap1, ease), attached,
    block: attached ? [...tcp] : [...(i < 3 ? path.pick : path.place)]
  }
}
