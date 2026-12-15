export type Frame = { id: number; time: number; p: number[]; q: number[]; yaw: number; cloud: boolean }
export type CloudView = '3D' | 'XY' | 'XZ' | 'YZ'
export type Point = [number, number, number]
export type CloudCamera = {view: CloudView; zoom: number; yaw: number; pitch: number; pan: [number, number]}
export const resetCloudCamera = (view: CloudView): CloudCamera => ({view, zoom:1, yaw:.55, pitch:.63, pan:[0,0]})
export type Stage = { score: number | null; converged: boolean | null; ms: number | null; metrics?: Record<string, number> }
export const states: Record<string, string> = {
  active: '已生效',
  suspended: '已挂起',
  suppressed: '仲裁淘汰',
  rejected: '匹配失败',
  incomplete: '明细缺失',
  precheck: '进入配准前拒绝',
  unattempted: '未尝试配准',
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
  precheck: '#ffbc88',
  unattempted: '#c3accf',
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
  batch_time_limit: '达到本批耗时上限',
  backlog: '队列积压',
  overload: '后端积压',
  success_cooldown: '成功后冷却',
  failure_cooldown: '失败后冷却',
  deferred_ground: '等待地面约束',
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
  onlineYaw?: number | null
  distance?: number | null
  heightDifference?: number | null
  entered?: boolean
  shifts: number[]
  reason: string
  hit?: string
  matchingMetrics?: Record<string, number | null>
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
  identity: { algorithm: string; version: string; mode: string; source_bag?: string }
  stages: StageEvent[]
  stageNames: Record<string, string>
  configFiles: string[]
  native: Record<string, {total: number; samples: {line: number; text: string; metrics: Metrics}[]}>
  nativePoses: Record<number, number[]>
  floors: string[]
  loopReplay?: ReplayThresholds | null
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
      searches?: Record<number, Search>
    }
  }
}
export type Search = { line: number; status: string; reason: string; eligible: number | null; kept: number | null; ids: number[]; pool: number[] }
export type ReplayThresholds = {ndt: number; score: number; precheck: number}
export type ReplayStage = 'before'|'ndt'|'fine'
export type ReplayVariant = 'baseline'|'trial'
export type ReplayTrial = {
  passed: boolean; reason: string; thresholds: ReplayThresholds; effectiveScoreThreshold: number
  heading: number | null; init: string; clouds: ReplayStage[]
  precheck: {enabled: boolean; ratio: number | null; hit: number; count: number; minHit: number}
  ndt: {score: number | null; converged: boolean | null}
  fine: {matcher:string; score:number|null; converged:boolean|null; valid:number|null; normalDot:number|null;
    rmse:number|null; internalP95:number|null; overlap:number|null; precision:number|null; p95:number|null}
}
export type PairReplay = {job:string; target:number; source:number; poseSource:'frontend'|'backend'} & Record<ReplayVariant, ReplayTrial>
export type Metrics = Record<string, string | number | boolean | null>
export type StageEvent = {
  id: number; stage: string; frame: number | null; time_ms: number; status: string; text: string
  metrics: Metrics; parameters: Metrics; source: string; cloud: boolean
  coordinate_frame: string; artifact_missing?: boolean; inputCloud: boolean
}
export type Topic = {
  name: string; type: string; serialization: string; count: number
  first: number | null; last: number | null; hz: number | null; maxGap: number | null; p95Gap: number | null
  gapSeries: number[]
}
export type BagData = {
  id: string; format: 'rosbag2'; name: string; directory: string
  files: Record<string, number>; duration: number; start: number; topics: Topic[]
  runs?: { directory: string; algorithm: string; version: string }[]
}
export type CloudInfo = {
  stamp: number; offset: number; frame: string; height: number; width: number
  total: number; valid: number; preview: number; pointStep: number; rowStep: number; dense: boolean
  fields: {name: string; offset: number; datatype: number; count: number; min?: number; max?: number}[]
  bounds: number[][] | null
  pointDetails?: string[]
  previousOffset?: number | null
  nextOffset?: number | null
}
export type ImuPoint = {
  offset: number; stamp: number; frame: string; orientation: (number | null)[]
  gyro: (number | null)[]; accel: (number | null)[]
  orientationCov: (number | null)[]; gyroCov: (number | null)[]; accelCov: (number | null)[]
}
export type Transform = { stamp: number; offset: number; parent: string; child: string; xyz: number[]; xyzw: number[] }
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
export async function api(path: string, body?: object, signal?: AbortSignal) {
  const res = await fetch('/api/' + path, {
    method: body ? 'POST' : 'GET',
    headers: { 'X-Analyzer': '1', 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
    signal,
  })
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || '本地数据服务不可用')
  return res
}
export function direction(e: Attempt) {
  const h = e.heading ?? e.yaw
  return h == null ? '未知' : h >= 150 ? '反向' : h <= 30 ? '同向' : '斜向'
}
