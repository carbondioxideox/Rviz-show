import { direction, fmt, phases, reasons, states, type Attempt, type Frame } from './model.ts'

export const directions = ['', '同向', '反向', '斜向', '未知']
export function selectAttempts(events: Attempt[], orientation: string, loggedOnly: boolean) {
  return events.filter(
    (e) => (!orientation || direction(e) === orientation) && (!loggedOnly || e.heading != null),
  )
}

export function groupByFrame(events: Attempt[]) {
  const groups = new Map<number, Attempt[]>()
  for (const e of events) {
    if (!groups.has(e.new)) groups.set(e.new, [])
    groups.get(e.new)!.push(e)
  }
  return groups
}

// Plot the sensor frame of the attempt. Audit and graph decisions can be much later.
export function triggerFrames(frames: Frame[], groups: Map<number, Attempt[]>) {
  return frames.filter((f) => groups.get(f.id)?.some((e) => e.phase !== 'graph' &&
    e.entered !== false && e.status !== 'unattempted' && e.status !== 'precheck'))
}

export function angleLabel(e: Attempt) {
  const a = e.heading ?? e.yaw
  if (a == null) return '方向未知'
  return (
    direction(e) +
    ' ' +
    fmt(a, 2) +
    '° · ' +
    (e.heading != null ? 'FOV 日志' : (e.poseSource ?? '最终图') + '估算')
  )
}

export function outcome(e: Attempt) {
  if (e.status === 'precheck' || e.status === 'unattempted')
    return states[e.status] + (e.reason && e.reason !== 'none' ? ' · ' + (reasons[e.reason] ?? e.reason) : '')
  if (e.status === 'incomplete') return '逐对明细缺失'
  if (e.phase === 'graph') return '仅图记录 · ' + states[e.status]
  const score =
    e.score == null ? '' : ' ' + fmt(e.score) + (e.threshold == null ? '' : ' / ' + fmt(e.threshold))
  if (e.match === true) return '匹配通过' + score
  if (e.match == null) return '结果未知'
  return '匹配失败' + score + ' · ' + (reasons[e.reason] || e.reason || '原因未知')
}

export function progression(e: Attempt) {
  return e.history
    .map((step) => {
      const when = step.save ? '保存阶段 ' : ''
      const why =
        step.kept != null
          ? '（保留 KF ' + step.kept + '）'
          : step.reason
            ? '（' + (reasons[step.reason] ?? step.reason) + '）'
            : ''
      return when + states[step.status] + why
    })
    .join(' → ')
}

export function trace(e: Attempt) {
  const parts = [phases[e.phase]]
  if (e.shifts.length)
    parts.push(
      '换帧 ' + e.shifts.join('、') + ' → ' + e.old + (e.duplicates ? '，去重 ' + e.duplicates : ''),
    )
  const ndt = e.stages.ndt
  const fine = e.stages.normal_gated_surfel ?? e.stages.surfel
  if (ndt)
    parts.push(
      'NDT ' + fmt(ndt.score) + (ndt.converged == null ? '' : ndt.converged ? ' 收敛' : ' 未收敛'),
    )
  if (fine) parts.push('Surfel ' + (fine.converged ? '收敛' : '未收敛'))
  return parts.join('  ·  ')
}
