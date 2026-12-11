export type Frame = { id: number; time: number; p: number[]; q: number[]; yaw: number; cloud: boolean }
export type Stage = { score: number | null; converged: boolean | null; ms: number | null }
export const states: Record<string, string> = {
  active: '已生效',
  suspended: '已挂起',
  suppressed: '仲裁淘汰',
  rejected: '匹配失败',
  incomplete: '明细缺失',
  pending: '待复核',
  restored: '恢复待复核',
  quarantined: '已隔离',
  passed: '匹配通过',
  unknown: '状态未知',
}
export const colors: Record<string, string> = {
  active: '#42dfa1',
  suspended: '#ffb04d',
  suppressed: '#bc97ff',
  rejected: '#ff7279',
  incomplete: '#8596af',
  pending: '#ecd274',
  restored: '#ecd274',
  quarantined: '#cb9fef',
  passed: '#64b1ff',
  unknown: '#95a8c4',
}
export const phases: Record<string, string> = {
  unspecified: '阶段未标注',
  online: '在线主检',
  audit: '在线补查',
  save: '保存补查',
  graph: '仅图记录',
}
export const reasons: Record<string, string> = {
  ndt_fitness_above_threshold: 'NDT 误差超过门限',
  ndt_not_converged: 'NDT 未收敛',
  normal_aware_score_below_threshold: '法向匹配得分低于门限',
  post_match_low_overlap: '配准后重叠不足',
  post_match_p95_above_threshold: '对应点距离 P95 超限',
  post_match_precision_below_threshold: '精确对应比例不足',
  surfel_not_converged: 'Surfel 未收敛',
  missing_candidate_summary: '有配准记录，缺少逐对判定',
  trial_residual_unresolved: '试算残差未消除',
  large_correction_stable: '大幅修正后保持稳定',
  cluster_peer_restored_after_promoted_active: '同组约束激活后恢复复核',
}
export type Attempt = {
  id: number
  old: number
  new: number
  status: string
  score: number | null
  threshold: number | null
  yaw: number | null
  poseSource?: string
  heading: number | null
  centerDistance?: number | null
  shifts: number[]
  reason: string
  hit?: string
  stages: Record<string, Stage>
  phase: string
  level?: number
  duplicates: number
  match: boolean | null
  lines: number[]
  line: number | null
  history: { status: string; line: number; reason?: string; kept?: number; save: boolean }[]
}
export type Dataset = {
  id: string
  focus?: string
  format: 'tum' | 'slam3d'
  directory: string
  name: string
  version: string
  frames: Frame[]
  globalMap: boolean
  plugins: {
    loop_closure: {
      name: string
      version: string
      events: Attempt[]
      log: string | null
      overview?: {
        online: { line: number; active: number; edges: number } | null
        save: { line: number; active: number; edges: number } | null
        counts: Record<string, number>
        verified: number
        ndtLimit: number | null
      }
      batches: Record<number, { total: number; entered: number; accepted: number; line: number }>
    }
  }
}
export type Layers = Record<string, boolean>
export const fmt = (v: number | null | undefined, n = 3) => (v == null ? '—' : v.toFixed(n))
export function clock(ms: number) {
  return (
    String(Math.floor(ms / 60000)).padStart(2, '0') +
    ':' +
    String(Math.floor(ms / 1000) % 60).padStart(2, '0') +
    '.' +
    Math.floor((ms % 1000) / 100)
  )
}
export async function api(path: string, body?: object) {
  const res = await fetch('/api/' + path, {
    method: body ? 'POST' : 'GET',
    headers: { 'X-Analyzer': '1', 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || '本地数据服务不可用')
  return res
}
export function direction(e: Attempt) {
  const h = e.heading ?? e.yaw
  return h == null ? '未知' : h >= 150 ? '反向' : h <= 30 ? '同向' : '斜向'
}
