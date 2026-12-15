<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import CloudPreview from './CloudPreview.vue'
import { api, fmt, phases, reasons, resetCloudCamera, states, type Attempt, type Dataset,
  type PairReplay, type Point, type ReplayStage, type ReplayThresholds, type ReplayVariant } from './model'

const p=defineProps<{data:Dataset;selection?:{source:number;target?:number;attempt?:number}}>()
const loop=p.data.plugins.loop_closure
const query=new URLSearchParams(location.search)
const queryID=(name:string)=>query.has(name)?Number(query.get(name)):undefined
const recommended=loop.events.filter(e=>e.phase==='online'&&e.reason==='normal_aware_score_below_threshold').at(-1) ?? loop.events[0]
const sources=p.data.frames.slice(1)
const wantedSource=p.selection?.source ?? queryID('pairSource') ?? recommended?.new
const source=ref(sources.find(f=>f.id===wantedSource)?.id ?? sources[0]?.id ?? p.data.frames[0].id)
const target=ref(p.selection?.target ?? queryID('pairTarget') ?? recommended?.old ?? p.data.frames[0].id)
const attemptId=ref(p.selection?.attempt ?? queryID('pairAttempt'))
const thresholds=ref<{[K in keyof ReplayThresholds]:number|''}>({...p.data.loopReplay ?? {ndt:.3,score:.55,precheck:.15}})
const poseSource=ref<'frontend'|'backend'>('frontend')
const result=shallowRef<PairReplay>()
const logs=ref('')
const error=ref('')
const cloudError=ref('')
const busy=ref(false)
const reading=ref(false)
const cloudStage=ref<ReplayStage>('before')
const stageLabels:Record<ReplayStage,string>={before:'配准前',ndt:'NDT 后',fine:'精配准后'}
const variantLabels:Record<ReplayVariant,string>={baseline:'原阈值复跑',trial:'新阈值复跑'}
const variants=['baseline','trial'] as const
const values=[['ndt','NDT 误差上限',20],['score','精配准分数下限',1],['precheck','粗重叠率下限',1]] as const
const camera=ref(resetCloudCamera('3D'))
type Preview={points:Float32Array;fields:Record<string,Float32Array>}
const overlays=shallowRef<Partial<Record<ReplayVariant,Preview>>>({})
let runRequest: AbortController | undefined
let cloudRequest: AbortController | undefined
let logRequest: AbortController | undefined

const candidates=computed(()=>loop.events.filter(e=>e.new===source.value))
const historyFrames=computed(()=>p.data.frames.filter(f=>f.id<source.value))
const attempts=computed(()=>candidates.value.filter(e=>e.old===target.value))
const attempt=computed(()=>attempts.value.find(e=>e.id===attemptId.value) ?? attempts.value.find(e=>e.phase==='online') ?? attempts.value[0])
const search=computed(()=>loop.searches?.[source.value])
const fineOriginal=computed(()=>Object.entries(attempt.value?.stages ?? {}).find(([name])=>name==='surfel'||name.startsWith('normal_gated')))
const effectiveThresholds=computed(()=>values.every(([key,,max])=>{
  const value=thresholds.value[key]
  return typeof value==='number'&&Number.isFinite(value)&&value>=0&&value<=max
}))
const canRun=computed(()=>p.data.loopReplay && effectiveThresholds.value && historyFrames.value.some(f=>f.id===target.value&&f.cloud)
  && sources.some(f=>f.id===source.value&&f.cloud))
const dirty=computed(()=>result.value && (result.value.poseSource!==poseSource.value ||
  values.some(([key])=>result.value!.trial.thresholds[key]!==thresholds.value[key])))
const hasClouds=computed(()=>result.value && variants.some(key=>result.value![key].clouds.length))
const bounds=computed<[Point,Point]|undefined>(()=>{
  const min:Point=[Infinity,Infinity,Infinity],max:Point=[-Infinity,-Infinity,-Infinity]
  for(const entry of Object.values(overlays.value)) {
    for(let i=0;i<entry.points.length;i+=3) {
      for(let j=0;j<3;j++) {
        min[j]=Math.min(min[j],entry.points[i+j]);max[j]=Math.max(max[j],entry.points[i+j])
      }
    }
  }
  return min.every(Number.isFinite)?[min,max]:undefined
})
const labels:Record<string,string>={...reasons, precheck_no_overlap:'粗预检无重叠',precheck_low_overlap:'粗重叠率或命中数不足',
  same_floor_z_drift_rescue_reject:'同层高度漂移保护拒绝',submap_window_overlap:'两端子图窗口重叠',
  normal_aware_internal_metrics_invalid:'法向匹配残差无效',normal_aware_surfel_normals_unavailable:'法向数据不足',
  post_match_overlap_below_threshold:'精配准重叠率低于门限',post_match_score_below_threshold:'精配准得分低于门限',
  acceptance_gate:'最终配准判定未通过',resolved_pair_duplicate_before_match:'视场换帧后的重复候选'}
const why=(text?:string)=>text&&text!=='none'?(labels[text]||text):'—'
const converged=(value?:boolean|null)=>value==null?'未执行或未记录':value?'已收敛':'未收敛'

function persist(job?:string) {
  const next=new URL(location.href)
  next.searchParams.set('source',p.data.directory)
  next.searchParams.set('pairSource',String(source.value))
  next.searchParams.set('pairTarget',String(target.value))
  if(attempt.value)next.searchParams.set('pairAttempt',String(attempt.value.id))
  else next.searchParams.delete('pairAttempt')
  if(job)next.searchParams.set('replayJob',job)
  else next.searchParams.delete('replayJob')
  history.replaceState(null,'',next)
}
function chooseEvent(e:Attempt) {source.value=e.new;target.value=e.old;attemptId.value=e.id}
function chooseSource(value:number) {
  source.value=value
  const known=loop.events.find(e=>e.new===value&&e.phase==='online') ?? candidates.value[0]
  target.value=known?.old ?? historyFrames.value.at(-1)?.id ?? value
  attemptId.value=known?.id
}
function chooseRetained(id:number) {
  const known=candidates.value.find(e=>e.phase==='online' && (e.old===id||e.shifts.includes(id)))
  if(known)chooseEvent(known)
  else {target.value=id;attemptId.value=undefined}
}
function setResult(incoming:PairReplay) {
  cloudStage.value=incoming.baseline.clouds.includes('fine') || incoming.trial.clouds.includes('fine') ? 'fine' :
    incoming.baseline.clouds.includes('ndt') || incoming.trial.clouds.includes('ndt') ? 'ndt' : 'before'
  result.value=incoming
  camera.value=resetCloudCamera('3D')
  persist(incoming.job)
}
async function refresh(restore?:string) {
  if((!restore&&!canRun.value)||busy.value)return
  const task=new AbortController();runRequest=task;busy.value=true;error.value=''
  const endpoint=p.data.id+'/loop-replay'
  const values={target:target.value,source:source.value,poseSource:poseSource.value,thresholds:{...thresholds.value}}
  try {
    const incoming:PairReplay=await (await api(restore?endpoint+'/'+restore:endpoint,restore?undefined:values,task.signal)).json()
    if(task.signal.aborted)return
    if(incoming.target!==target.value||incoming.source!==source.value)throw Error('历史结果与所选帧对不一致')
    if(restore){thresholds.value={...incoming.trial.thresholds};poseSource.value=incoming.poseSource}
    setResult(incoming)
  } catch(cause) {if(!task.signal.aborted)error.value=String(cause)}
  finally {if(runRequest===task)busy.value=false}
}
async function readLog(kind:'pair'|'search') {
  logRequest?.abort();logs.value=''
  const task=new AbortController();logRequest=task
  const id=attempt.value?.id
  if(kind==='pair'&&id==null)return
  try {
    const data=await (await api(p.data.id+(kind==='pair'?'/evidence/loop_closure/'+id:'/search/'+source.value),undefined,task.signal)).json()
    if(!task.signal.aborted) logs.value=(Array.isArray(data)?data:[data]).map(r=>`L${r.n}  ${r.text}`).join('\n')
  } catch(cause) {if(!task.signal.aborted)logs.value=String(cause)}
}
watch([source,target,attemptId],()=>{
  runRequest?.abort();runRequest=undefined;busy.value=false;result.value=undefined;error.value=''
  logRequest?.abort();logs.value='';persist()
  poseSource.value=attempt.value?.phase==='save'||attempt.value?.poseSource==='backend'?'backend':'frontend'
})
watch([result,cloudStage],async ([job,stage])=>{
  cloudRequest?.abort();cloudRequest=undefined;overlays.value={};cloudError.value='';reading.value=false
  if(!job)return
  const task=new AbortController();cloudRequest=task;reading.value=true
  async function load(key:ReplayVariant) {
    if(!job?.[key].clouds.includes(stage))return undefined
    const endpoint=p.data.id+'/loop-replay/'+job.job+'/'+key+'/'+stage+'/'
    const [targetCloud,sourceCloud]=await Promise.all(['target','source'].map(async role=>
      new Float32Array(await (await api(endpoint+role,undefined,task.signal)).arrayBuffer())))
    const points=new Float32Array(targetCloud.length+sourceCloud.length)
    points.set(targetCloud);points.set(sourceCloud,targetCloud.length)
    const roles=new Float32Array(points.length/3);roles.fill(1,targetCloud.length/3)
    return {points,fields:{pair_role:roles}}
  }
  try {
    const [baseline,trial]=await Promise.all(variants.map(load))
    if(!task.signal.aborted)overlays.value={baseline,trial}
  } catch(cause) {if(!task.signal.aborted)cloudError.value=String(cause)}
  finally {if(cloudRequest===task)reading.value=false}
})
const savedJob=query.get('replayJob')
if(savedJob&&/^[0-9a-f]{24}$/.test(savedJob))void refresh(savedJob)
else if(!historyFrames.value.some(f=>f.id===target.value))chooseSource(source.value)
onBeforeUnmount(()=>{runRequest?.abort();cloudRequest?.abort();logRequest?.abort()})
</script>

<template>
  <main class="diagnostic-workspace loop-workbench">
    <section class="diag-hero">
      <div><h1>回环实验</h1><p class="muted">{{ data.name }} · {{ data.identity.algorithm }} {{ data.identity.version }} · 固定帧对</p></div>
      <div class="pair-id" v-if="historyFrames.length">KF {{ target }} <span>→</span> {{ source }}</div>
    </section>
    <div class="pair-head">
      <section class="diag-card">
        <h2>候选与关键帧</h2>
        <div class="pair-controls">
          <label>查询帧 <select :value="source" aria-label="查询关键帧" :disabled="busy||!sources.length"
            @change="chooseSource(Number(($event.target as HTMLSelectElement).value))">
            <option v-for="f in sources" :key="f.id" :value="f.id">KF {{ f.id }}{{ f.cloud?'':' · 缺点云' }}</option>
          </select></label>
          <label>历史目标 <select v-model.number="target" aria-label="历史目标关键帧" :disabled="busy||!historyFrames.length">
            <option v-for="f in historyFrames" :key="f.id" :value="f.id">KF {{ f.id }}{{ f.cloud?'':' · 缺点云' }}</option>
          </select></label>
          <button v-if="recommended" class="button" :disabled="busy" @click="chooseEvent(recommended)">示例 KF {{ recommended.old }} → {{ recommended.new }}</button>
        </div>
        <p v-if="search" class="pair-meta">
          {{ search.status==='selected'?'已检索':search.status==='skipped'?'跳过检索':'候选为空' }} · {{ search.eligible??'—' }} 入池 / {{ search.kept??'—' }} 保留
          <button v-if="search.line" class="button" @click="readLog('search')">检索日志</button>
          <span v-if="search.reason">{{ why(search.reason) }}</span>
        </p>
        <div v-if="search?.ids.length" class="pair-controls">
          <span class="muted">原检索保留</span>
          <button v-for="id in search.ids" :key="id" class="button" :disabled="busy"
            :aria-pressed="target===id||attempt?.shifts.includes(id)" @click="chooseRetained(id)">KF {{ id }}</button>
        </div>
        <details v-if="search?.pool.length"><summary>全部初筛候选</summary><p class="muted">{{ search.pool.join('、') }}</p></details>
        <p v-if="!search" class="muted">此查询帧没有检索日志。</p>
        <label v-if="candidates.length" class="pair-attempt">记录中的帧对
          <select :value="attempt?.id ?? ''" aria-label="原运行帧对记录" :disabled="busy" @change="e=>{const item=candidates.find(x=>x.id===Number((e.target as HTMLSelectElement).value));if(item)chooseEvent(item)}">
            <option value="" disabled>选择一条记录</option>
            <option v-for="e in candidates" :key="e.id" :value="e.id">KF {{ e.old }} → {{ e.new }} · {{ phases[e.phase] }} · {{ states[e.status] }}</option>
          </select>
        </label>
        <p v-if="attempt?.shifts.length" class="muted">视场换帧 {{ attempt.shifts.map(x=>'KF '+x).join('、') }} → KF {{ target }}</p>
      </section>
      <section class="diag-card">
        <h2>阈值复跑</h2>
        <template v-if="data.loopReplay">
          <form @submit.prevent="refresh()">
            <div class="threshold-fields">
              <label v-for="[key,title,max] in values" :key="key">{{ title }}
                <input v-model.number="thresholds[key]" type="number" min="0" :max="max" step="any" :aria-label="title" :disabled="busy" required>
                <small class="muted">原值 {{ data.loopReplay[key] }}</small>
              </label>
            </div>
            <div class="pair-controls run-controls">
              <label>初值来源 <select v-model="poseSource" aria-label="复跑位姿来源" :disabled="busy">
                <option value="frontend">已保存前端位姿</option><option value="backend">最终位姿图</option>
              </select></label>
              <button class="button primary" type="submit" :disabled="busy||!canRun">{{ busy?'正在复跑两组阈值…':'运行并比较' }}</button>
              <button class="button" type="button" :disabled="busy" @click="thresholds={...data.loopReplay!}">恢复原阈值</button>
              <a v-if="hasClouds" class="button cloud-link" href="#loop-clouds">查看子图</a>
            </div>
          </form>
          <p class="muted">NDT 越低越好，填 0 可关闭该上限。精配准得分需高于门限。</p>
          <p class="muted">复跑使用保存的点云和位姿重建子图，固定历史目标与查询帧。线上地面就绪状态和当时的位姿图可能与保存结果不同。这里的通过仅指通过配准判定。</p>
          <p v-if="dirty" class="pair-notice">参数已改动，下方仍展示上一次的运行结果。</p>
        </template>
        <p v-else class="muted">此运行可查看历史候选与配准记录。离线执行需要对应算法的运行器。</p>
        <p v-if="error" class="diag-error" role="alert">{{ error }}</p>
      </section>
    </div>

    <section class="diag-card pair-section">
      <div class="pair-controls section-title"><h2>配准判定</h2>
        <button class="button" :disabled="!attempt?.lines.length" @click="readLog('pair')">原运行日志</button>
        <button v-if="logs" class="button" @click="logs=''">收起日志</button>
      </div>
      <div class="table-scroll">
        <table class="diag-table">
          <thead><tr><th scope="col">步骤</th><th scope="col">原运行记录</th>
            <th v-for="key in variants" :key="key" scope="col">{{ variantLabels[key] }}</th></tr></thead>
          <tbody>
            <tr><th scope="row">候选</th><td>{{ attempt ? phases[attempt.phase] : '无此帧对记录' }}
              <small v-if="attempt?.heading!=null">方向差 {{ fmt(attempt.heading,2) }}°</small></td>
              <td v-for="key in variants" :key="key">{{ result?'固定 KF '+target+' → '+source:'—' }}
                <small v-if="result?.[key].heading!=null">方向差 {{ fmt(result[key].heading,2) }}°</small></td></tr>
            <tr><th scope="row">粗重叠预检</th><td>{{ fmt(attempt?.matchingMetrics?.precheck,4) }}
              <small v-if="attempt?.hit && attempt.hit!=='0/0'">命中 {{ attempt.hit }}</small></td>
              <td v-for="key in variants" :key="key">{{ !result?'—':!result[key].precheck.enabled?'未启用':result[key].precheck.ratio==null?'未执行':fmt(result[key].precheck.ratio,4)+' / '+fmt(result[key].thresholds.precheck,4) }}
                <small v-if="result?.[key].precheck.count">命中 {{ result[key].precheck.hit }} / {{ result[key].precheck.count }} · 至少 {{ result[key].precheck.minHit }} 个</small></td></tr>
            <tr><th scope="row">NDT 粗配准</th><td>{{ fmt(attempt?.stages.ndt?.score,6) }}
              <small v-if="attempt?.stages.ndt">{{ converged(attempt.stages.ndt.converged) }} · {{ fmt(attempt.stages.ndt.ms,1) }} ms</small>
              <small v-if="loop.overview?.ndtLimit!=null">记录上限 {{ fmt(loop.overview.ndtLimit,3) }}</small></td>
              <td v-for="key in variants" :key="key">{{ fmt(result?.[key].ndt.score,6) }}
                <small v-if="result">{{ converged(result[key].ndt.converged) }} · 上限 {{ result[key].thresholds.ndt || '已关闭' }}</small></td></tr>
            <tr><th scope="row">精配准</th><td>{{ fmt(fineOriginal?.[1].score ?? attempt?.score,6) }}
              <small v-if="fineOriginal">{{ fineOriginal[0] }} · {{ converged(fineOriginal[1].converged) }} · {{ fmt(fineOriginal[1].ms,1) }} ms</small>
              <small v-if="attempt?.threshold!=null">下限 {{ fmt(attempt.threshold,3) }}</small></td>
              <td v-for="key in variants" :key="key">{{ fmt(result?.[key].fine.score,6) }}
                <small v-if="result">{{ converged(result[key].fine.converged) }} · 下限 {{ fmt(result[key].effectiveScoreThreshold,3) }}</small>
                <small v-if="result?.[key].fine.converged!=null">{{ result[key].fine.matcher }}</small></td></tr>
            <tr><th scope="row">法向与残差</th><td v-if="fineOriginal?.[1].metrics?.rmse!=null">有效比 {{ fmt(fineOriginal[1].metrics.valid,4) }} · RMSE {{ fmt(fineOriginal[1].metrics.rmse,4) }} m
              <small>法向均值 {{ fmt(fineOriginal[1].metrics.dot,4) }} · P95 {{ fmt(fineOriginal[1].metrics.p95,4) }} m</small></td><td v-else>—</td>
              <td v-for="key in variants" :key="key"><template v-if="result?.[key].fine.rmse!=null">有效比 {{ fmt(result[key].fine.valid,4) }} · RMSE {{ fmt(result[key].fine.rmse,4) }} m
                <small>法向均值 {{ fmt(result[key].fine.normalDot,4) }} · P95 {{ fmt(result[key].fine.internalP95,4) }} m</small></template><template v-else>—</template></td></tr>
            <tr><th scope="row">精配准后对应点</th><td v-if="attempt?.matchingMetrics?.overlap!=null">重叠 {{ fmt(attempt.matchingMetrics.overlap,4) }} · 精确比 {{ fmt(attempt.matchingMetrics.precision,4) }}
              <small>距离 P95 {{ fmt(attempt.matchingMetrics.p95,4) }} m</small></td><td v-else>—</td>
              <td v-for="key in variants" :key="key"><template v-if="result?.[key].fine.overlap!=null">重叠 {{ fmt(result[key].fine.overlap,4) }} · 精确比 {{ fmt(result[key].fine.precision,4) }}
                <small>距离 P95 {{ fmt(result[key].fine.p95,4) }} m</small></template><template v-else>—</template></td></tr>
            <tr><th scope="row">最终状态</th><td>{{ attempt?states[attempt.status]||attempt.status:'—' }}<small v-if="attempt?.reason">{{ why(attempt.reason) }}</small></td>
              <td v-for="key in variants" :key="key"><template v-if="result"><b :class="result[key].passed?'pass':'fail'">{{ result[key].passed?'配准通过':'配准未通过' }}</b>
                <small v-if="result[key].reason">{{ why(result[key].reason) }}</small></template><template v-else>—</template></td></tr>
          </tbody>
        </table>
      </div>
      <pre v-if="logs" class="inspector-log">{{ logs }}</pre>
    </section>

    <section id="loop-clouds" class="diag-card pair-section">
      <div class="pair-controls section-title"><h2>子图对照</h2>
        <button v-for="(label,key) in stageLabels" :key="key" class="button" :aria-pressed="cloudStage===key"
          :disabled="!result||!variants.some(v=>result?.[v].clouds.includes(key))" @click="cloudStage=key">{{ label }}</button>
      </div>
      <p v-if="!result" class="muted">运行比较后，这里会显示算法实际使用和输出的子图。</p>
      <p v-else-if="!hasClouds" class="muted">这次复跑在生成配准子图前结束。具体原因见配准判定。</p>
      <p v-if="reading" class="muted" role="status">正在读取子图…</p>
      <p v-if="cloudError" class="diag-error" role="alert">{{ cloudError }}</p>
      <template v-if="hasClouds&&!reading&&!cloudError">
        <p class="muted">同一目标雷达坐标系。两侧同步旋转、平移和缩放。</p>
        <div class="comparison-grid">
          <div v-for="key in variants" :key="key">
            <CloudPreview v-if="overlays[key]" v-model:camera="camera" :points="overlays[key]!.points"
              :fields="overlays[key]!.fields" :fixed-bounds="bounds" :title="variantLabels[key]" comparison/>
            <div v-else class="unavailable"><strong>{{ variantLabels[key] }}</strong><p>此步骤无点云 · {{ why(result?.[key].reason) }}</p></div>
          </div>
        </div>
      </template>
    </section>
  </main>
</template>

<style scoped>
.loop-workbench{display:block}
.pair-id{padding:10px 14px;border:1px solid #3b6174;border-radius:7px;background:#142637;font:600 1.15rem var(--mono,monospace)}
.pair-id span{color:#68d7cc;padding:0 3px}
.pair-head,.comparison-grid{display:grid;gap:14px;grid-template-columns:repeat(2,minmax(0,1fr))}
.pair-section{margin-top:14px}
.pair-controls{display:flex;align-items:center;flex-wrap:wrap;gap:8px 13px}
.pair-controls label,.pair-attempt{display:flex;align-items:center;gap:8px}
.pair-attempt{margin-top:12px;flex-wrap:wrap}
.pair-attempt select{min-width:0}
.pair-meta{display:flex;align-items:center;flex-wrap:wrap;gap:8px 12px;margin:10px 0}
.threshold-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:9px}
.threshold-fields label{display:grid;gap:5px;font-size:13px}
.threshold-fields input{width:100%;min-width:0;padding:7px;border:1px solid #405469;border-radius:5px;background:#142435;color:#eaf5fd}
.run-controls{margin-top:13px}.pair-notice{color:#efbf85}
.cloud-link{text-decoration:none}
.section-title h2{margin:0}
.table-scroll{overflow:auto;margin-top:9px}
.diag-table td small{display:block;color:#a8bed2;margin-top:3px}
.diag-table td,.diag-table th{vertical-align:top}
.diag-table td{min-width:160px}
.pass{color:#83e6ba}.fail{color:#ffb098}
.unavailable{min-height:235px;padding:15px;border:1px solid #2b3e50;border-radius:8px;background:#101c29}
@media(max-width:900px){.pair-head{grid-template-columns:minmax(0,1fr)}}
@media(max-width:790px){.comparison-grid{grid-template-columns:minmax(0,1fr)}}
</style>
