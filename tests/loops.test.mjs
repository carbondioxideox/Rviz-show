import test from 'node:test'
import assert from 'node:assert/strict'
import {
  angleLabel,
  groupByFrame,
  selectAttempts,
  triggerFrames,
  outcome,
  progression,
  trace,
} from '../frontend/src/loops.ts'

const base = {
  new: 4,
  old: 1,
  phase: 'online',
  heading: null,
  yaw: 18,
  shifts: [],
  stages: {},
  status: 'rejected',
  match: false,
}
const reverse = { ...base, old: 2, heading: 150 }
const entries = [
  base,
  reverse,
  { ...base, new: 5, heading: 30 },
  { ...base, new: 7, heading: 99 },
  { ...base, new: 8, heading: 0 },
]
test('direction uses FOV first, includes thresholds and treats zero as measured', () => {
  assert.deepEqual(selectAttempts(entries, '反向', false), [reverse])
  assert.equal(selectAttempts(entries, '同向', false).length, 3)
  assert.equal(selectAttempts(entries, '同向', true).length, 2)
  assert.equal(selectAttempts(entries, '斜向', true).length, 1)
  assert.equal(selectAttempts(entries, '', true).length, 4)
  assert.match(angleLabel(base), /最终图估算/)
  assert.match(angleLabel(reverse), /反向 150.00° · FOV 日志/)
  assert.equal(angleLabel({ ...base, yaw: null }), '方向未知')
})
test('navigation follows frame time, counts one location per frame and ignores graph-only edges', () => {
  const frames = [3, 5, 4, 10, 8, 7].map((id) => ({ id }))
  const groups = groupByFrame([...entries, { ...base, phase: 'graph', new: 10 }])
  assert.deepEqual(
    triggerFrames(frames, groups).map((f) => f.id),
    [5, 4, 8, 7],
  )
  assert.equal(groups.get(4).length, 2)
  assert.deepEqual(triggerFrames(frames, groupByFrame([])), [])
})
test('match decision and later graph changes remain distinct', () => {
  const e = {
    ...base,
    match: true,
    status: 'active',
    score: 0.71,
    threshold: null,
    history: [{ status: 'suspended' }, { save: true, status: 'active' }],
  }
  assert.equal(outcome(e), '匹配通过 0.710')
  assert.equal(progression(e), '已挂起 → 保存阶段 已生效')
  assert.equal(outcome({ ...base, status: 'incomplete' }), '逐对明细缺失')
  assert.equal(
    outcome({ ...base, reason: 'ndt_fitness_above_threshold', score: null }),
    '匹配失败 · NDT 误差超过门限',
  )
  assert.match(
    trace({ ...base, shifts: [1, 2], duplicates: 1, stages: { ndt: { score: 0, converged: true } } }),
    /去重 1.*NDT 0.000 收敛/,
  )
})
