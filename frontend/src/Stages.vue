<script setup lang="ts">
import { computed, nextTick, ref, shallowRef, watch, onBeforeUnmount } from 'vue'
import { api, fmt, phases, reasons, states, type Dataset, type Frame } from './model'
import CloudPreview from './CloudPreview.vue'
import Sparkline from './Sparkline.vue'

const p = defineProps<{data: Dataset; frame?: Frame}>()
const emit = defineEmits<{ openFrame: [number]; openLoop: [{source:number;target?:number;attempt?:number}] }>()
const stage = ref('keyframe')
const selection = ref<number>()
const filterFrame = ref(false)
const logText = ref('')
const cloud = shallowRef(new Float32Array(0))
const cloudKind = ref<'input'|'output'>('output')
const deskew = shallowRef(new Float32Array(0))
const floorName = ref('')
const floorCanvas = ref<HTMLCanvasElement>()
const floorInfo = ref<{width:number;height:number;step:number;yaml?:string}>()
const floorError = ref('')
const problem = ref('')
const configs = ref('')
const chosenConfig = ref('')
const frame = computed(()=>p.frame||p.data.frames[0])
const activeLoop = computed(()=>p.data.plugins.loop_closure.events.filter(e=>e.new===frame.value.id))
const search = computed(()=>p.data.plugins.loop_closure.searches?.[frame.value.id])
const overview = p.data.plugins.loop_closure.overview
const native = computed(()=>p.data.native[stage.value])
const lioPose = computed(()=>p.data.nativePoses[frame.value.id])
const nativeMetrics = computed(()=>{
  const rows=native.value?.samples||[]
  const keys=new Set(rows.flatMap(e=>Object.keys(e.metrics)))
  return [...keys].filter(k=>rows.some(e=>typeof e.metrics[k]==='number')).map(k=>[
    k,rows.map(e=>typeof e.metrics[k]==='number'?e.metrics[k] as number:null)
  ] as const)
})
const events = computed(()=>p.data.stages.filter(e=>e.stage===stage.value))
const visible = computed(()=>filterFrame.value?events.value.filter(e=>e.frame===frame.value.id):events.value)
const selected = computed(()=>visible.value.find(e=>e.id===selection.value)||visible.value.at(0))
const chosenCloudKind = computed(()=>selected.value?.inputCloud && (cloudKind.value==='input' || !selected.value.cloud) ? 'input' : 'output')
const numericMetrics = computed(()=>{
  const items=new Map<string,(number|null)[]>()
  const rows=visible.value.slice(-300)
  for (const e of rows) for (const [k,v] of Object.entries(e.metrics)) if(typeof v==='number'&&!items.has(k))items.set(k,[])
  for (const [k,series] of items) for (const row of rows) {
    const v=row.metrics[k]
    series.push(typeof v==='number'?v:null)
  }
  return [...items].slice(0,16)
})
const kept = computed(()=>p.data.frames.filter(f=>f.cloud).length)
const labels: Record<string,string> = {observed:'已记录',passed:'通过',rejected:'拒绝',skipped:'跳过',
  not_attempted:'未尝试',disabled:'未启用',unknown:'状态未知'}
let cloudTask: AbortController | undefined
let configTask: AbortController | undefined
let deskewTask: AbortController | undefined
let floorTask: AbortController | undefined
watch([selected,chosenCloudKind], async ([e,kind])=>{
  cloudTask?.abort()
  cloud.value=new Float32Array(0);problem.value=''
  if(!e || !(kind==='input'?e.inputCloud:e.cloud)) return
  const task=new AbortController();cloudTask=task
  try {
    const points=new Float32Array(await (await api(p.data.id+'/stage-cloud/'+e.id+'?kind='+kind,undefined,task.signal)).arrayBuffer())
    if(!task.signal.aborted)cloud.value=points
  } catch(error) {if(!task.signal.aborted)problem.value=String(error)}
},{immediate:true})
watch(chosenConfig, async name=>{
  configTask?.abort();configs.value=''
  if(!name)return
  const task=new AbortController();configTask=task
  try {
    const result=await (await api(p.data.id+'/configuration/'+encodeURIComponent(name),undefined,task.signal)).json()
    if(!task.signal.aborted)configs.value=result.text
  } catch(err) {if(!task.signal.aborted)configs.value=String(err)}
})
watch([stage, frame],async ([panel,kf])=>{
  deskewTask?.abort();deskew.value=new Float32Array(0)
  if(panel!=='deskew'||p.data.format!=='slam3d'||!kf.cloud)return
  const task=new AbortController();deskewTask=task
  try {
    const pts=new Float32Array(await (await api(p.data.id+'/cloud/'+kf.id,undefined,task.signal)).arrayBuffer())
    if(!task.signal.aborted)deskew.value=pts
  } catch(error) {if(!task.signal.aborted)problem.value=String(error)}
})
watch([stage,floorName],async ([panel,name])=>{
  floorTask?.abort();floorInfo.value=undefined;floorError.value=''
  if(panel!=='mapping'||!name)return
  const task=new AbortController();floorTask=task
  try {
    const response=await api(p.data.id+'/floor/'+encodeURIComponent(name),undefined,task.signal)
    const header=response.headers.get('X-Floor-Info')
    if(!header)throw Error('缺少栅格元数据')
    const info=JSON.parse(atob(header))
    const gray=new Uint8Array(await response.arrayBuffer())
    if(task.signal.aborted)return
    floorInfo.value=info
    await nextTick()
    const canvas=floorCanvas.value
    if(!canvas||task.signal.aborted)return
    const ctx=canvas.getContext('2d')
    canvas.width=Math.ceil(info.width/info.step)
    canvas.height=Math.ceil(info.height/info.step)
    if(!ctx||gray.length!==canvas.width*canvas.height)throw Error('栅格预览尺寸无效')
    const image=ctx.createImageData(canvas.width,canvas.height)
    for(let j=0;j<gray.length;j++){
      const k=j*4
      image.data[k]=gray[j];image.data[k+1]=gray[j];image.data[k+2]=gray[j];image.data[k+3]=255
    }
    ctx.putImageData(image,0,0)
  } catch(error) {if(!task.signal.aborted)floorError.value=String(error)}
})
watch([stage, frame],()=>{logText.value='';selection.value=undefined})
onBeforeUnmount(()=>{cloudTask?.abort();configTask?.abort();deskewTask?.abort();floorTask?.abort()})
async function sourceLog(kind:'search'|'loop', id:number) {
  const currentStage=stage.value,currentFrame=frame.value.id
  try {
    const endpoint=kind==='search'?'/search/'+id:'/evidence/loop_closure/'+id
    const json=await (await api(p.data.id+endpoint)).json()
    const rows=Array.isArray(json)?json:[json]
    if(stage.value===currentStage&&frame.value.id===currentFrame)
      logText.value=rows.map(r=>'L'+r.n+'  '+r.text).join('\n')
  } catch(error) {
    if(stage.value===currentStage&&frame.value.id===currentFrame)logText.value=String(error)
  }
}
function coverage(key:string) {
  const n=p.data.stages.filter(e=>e.stage===key).length
  if(n)return n+' 条阶段记录'
  if(key==='retrieval'&&p.data.plugins.loop_closure.searches&&Object.keys(p.data.plugins.loop_closure.searches).length)return '候选日志'
  if(key==='registration'&&p.data.plugins.loop_closure.events.length)return '配准日志与图记录'
  if(key==='graph'&&overview&&(overview.online||overview.save))return '优化快照'
  if(key==='keyframe')return '保存轨迹'
  if(key==='mapping'&&p.data.globalMap)return '全局地图'
  if(key==='deskew'&&p.data.format==='slam3d'&&kept.value)return '保存的去畸变点云'
  if(key==='odometry'&&Object.keys(p.data.nativePoses).length)return '前端位姿与运行日志'
  if(key==='input'&&p.data.identity.source_bag)return '关联原始录包'
  if(p.data.native[key])return p.data.native[key].total+' 条运行日志'
  return '未记录'
}
</script>
<template>
  <div class="diagnostic-workspace">
    <section class="diag-hero">
      <div><div class="diag-kicker">阶段证据</div><h1>{{ data.name }}</h1>
        <p class="muted">{{ data.identity.algorithm }} {{ data.identity.version }} · 当前 KF {{ frame.id }} · {{ frame.time }} ms</p></div>
      <button class="button" @click="$emit('openFrame',frame.id)">返回三维检查器</button>
    </section>
    <div class="diag-grid">
      <aside class="diag-card topic-list">
        <h2>算法处理链</h2>
        <button v-for="(name,key) in data.stageNames" :key="key" class="topic-item" :class="{on:stage===key}" @click="stage=key">
          <strong>{{ name }}</strong><small>{{ coverage(key) }}</small>
        </button>
        <button class="topic-item" :class="{on:stage==='config'}" @click="stage='config'">
          <strong>运行配置</strong><small>{{ data.configFiles.length }} 份已保存</small>
        </button>
      </aside>
      <section class="diag-card stage-panel">
        <h2>{{ data.stageNames[stage] || '运行配置' }}</h2>
        <button v-if="stage==='retrieval'||stage==='registration'" class="button"
          @click="$emit('openLoop',{source:frame.id})">在回环实验中查看当前帧</button>
        <template v-if="stage==='config'">
          <p class="muted">文件来自这次运行目录。只有明确保存了合并配置或提供参数记录，才能核对某项生效值。</p>
          <label>查看配置 <select v-model="chosenConfig" aria-label="查看配置"><option value="">选择文件</option>
            <option v-for="name in data.configFiles" :key="name">{{ name }}</option></select></label>
          <pre class="inspector-log" v-if="chosenConfig">{{ configs }}</pre>
        </template>
        <template v-else>
          <p v-if="stage==='input'&&data.identity.source_bag" class="diag-detail">
            <a :href="'/?source='+encodeURIComponent(data.identity.source_bag)" target="_blank" rel="noopener">打开本次使用的原始录包</a>
          </p>
          <div v-if="stage==='keyframe'" class="diag-metrics">
            <div><small>关键帧</small><strong>{{ frame.id }} / {{ data.frames.length }} 帧</strong></div>
            <div><small>最终轨迹位置 XYZ</small><code>{{ frame.p.map(v=>fmt(v,3)).join(' / ') }} m</code></div>
            <div><small>最终轨迹姿态 xyzw</small><code>{{ frame.q.map(v=>fmt(v,4)).join(' / ') }}</code></div>
            <div><small>逐帧点云</small><strong>{{ kept }} 帧可读 · 当前{{ frame.cloud?'有':'无' }}</strong></div>
          </div>
          <div v-if="stage==='odometry'&&lioPose" class="diag-metrics">
            <div><small>同帧前端位置 XYZ（前端基准）</small><code>{{ lioPose.slice(0,3).map(v=>fmt(v)).join(' / ') }} m</code></div>
            <div><small>优化后位置 XYZ（最终图）</small><code>{{ frame.p.map(v=>fmt(v)).join(' / ') }} m</code></div>
            <div><small>前端姿态 xyzw</small><code>{{ lioPose.slice(3).map(v=>fmt(v,4)).join(' / ') }}</code></div>
            <div><small>最终图姿态 xyzw</small><code>{{ frame.q.map(v=>fmt(v,4)).join(' / ') }}</code></div>
            <p class="muted">按扫描结束时间对齐。前端与最终图各自保留原坐标基准。</p>
          </div>
          <CloudPreview v-if="stage==='deskew'&&data.format==='slam3d'&&frame.cloud"
            :points="deskew" :title="'KF '+frame.id+' 保存的去畸变点云'"/>
          <p v-if="stage==='deskew'&&problem" class="diag-error">{{ problem }}</p>
          <div v-if="stage==='graph'&&overview" class="diag-metrics">
            <div><small>在线末次有效回环</small><strong>{{ overview.online?.active??'—' }}</strong></div>
            <div><small>保存末次有效回环</small><strong>{{ overview.save?.active??'—' }}</strong></div>
          </div>
          <div v-if="stage==='mapping'&&data.globalMap" class="diag-metrics">
            <div><small>全局点云</small><strong>已保存</strong></div><div><small>轨迹节点</small><strong>{{ data.frames.length }}</strong></div>
            <button class="button" @click="$emit('openFrame',frame.id)">查看全局点云</button>
          </div>
          <div v-if="stage==='mapping'&&data.floors.length" class="diag-detail">
            <label>二维栅格 <select v-model="floorName" aria-label="二维栅格">
              <option value="">选择楼层</option><option v-for="name in data.floors" :key="name">{{ name }}</option>
            </select></label>
            <p v-if="floorError" class="diag-error" role="alert">{{ floorError }}</p>
            <template v-if="floorInfo">
              <p class="muted">原图 {{ floorInfo.width }} × {{ floorInfo.height }} · 预览每 {{ floorInfo.step }} 像素取样</p>
              <canvas ref="floorCanvas" aria-label="二维栅格预览" style="width:min(100%,650px);image-rendering:pixelated"></canvas>
              <details v-if="floorInfo.yaml"><summary>地图分辨率、原点与楼层元数据</summary><pre class="inspector-log">{{ floorInfo.yaml }}</pre></details>
            </template>
          </div>
          <div v-if="stage==='retrieval'&&search" class="diag-detail">
            <p>{{ ({skipped:'跳过检索',selected:'保留候选',empty:'候选为空'} as Record<string,string>)[search.status] || search.status }}
              {{ reasons[search.reason] || search.reason }}</p>
            <p>候选池 {{ search.eligible??'—' }} · 保留 {{ search.kept??'—' }} · {{ search.ids.join('、') }}</p>
            <details v-if="search.pool.length"><summary>完整初筛池</summary><p class="inspector-log">{{ search.pool.join('、') }}</p></details>
            <button class="button" @click="sourceLog('search',frame.id)">检索日志 L{{ search.line }}</button>
          </div>
          <table v-if="stage==='registration'&&activeLoop.length" class="diag-table">
            <thead><tr><th>帧对</th><th>阶段</th><th>状态</th><th>NDT</th><th>精配准</th><th>证据</th></tr></thead>
            <tbody><tr v-for="e in activeLoop" :key="e.id"><td>{{ e.old }} → {{ e.new }}</td><td>{{ phases[e.phase] }}</td>
              <td>{{ states[e.status] }}</td><td>{{ fmt(e.stages.ndt?.score,5) }}</td><td>{{ fmt(e.score,5) }} / {{ fmt(e.threshold,3) }}</td>
              <td><button class="button" :disabled="!e.lines.length" @click="sourceLog('loop',e.id)">查看原始记录</button>
                <button class="button" @click="$emit('openLoop',{source:e.new,target:e.old,attempt:e.id})">对照帧对</button></td></tr></tbody>
          </table>
          <pre v-if="logText" class="inspector-log">{{ logText }}</pre>
          <p v-if="!events.length && !native" class="muted">
            {{ coverage(stage)==='未记录'?'本次运行没有导出该阶段的中间数据。':'未导出本阶段的独立调试输入与输出。' }}
          </p>
          <template v-if="events.length">
            <label><input v-model="filterFrame" type="checkbox"> 只显示当前关键帧</label>
            <div v-if="numericMetrics.length" class="metric-charts">
              <section v-for="[name,values] in numericMetrics" :key="name"><h3>{{ name }}</h3><Sparkline :values="values"/></section>
            </div>
            <p v-if="!visible.length" class="muted">当前帧没有阶段记录</p>
            <div v-else class="diag-detail">
              <label>阶段事件
                <select :value="selected?.id" aria-label="阶段事件" @change="selection=Number(($event.target as HTMLSelectElement).value)">
                  <option v-for="e in visible" :key="e.id" :value="e.id">{{ e.frame==null?'': 'KF '+e.frame+' · ' }}{{ e.time_ms }} ms · {{ labels[e.status] }}</option>
                </select>
              </label>
              <div v-if="selected">
                <p>{{ selected.text || labels[selected.status] }} · {{ selected.source }}</p>
                <button class="button" v-if="selected.frame!=null" @click="$emit('openFrame',selected.frame)">转到 KF {{ selected.frame }}</button>
                <div class="diag-grid stage-values">
                  <section v-for="[heading,data] in [['指标',selected.metrics],['实际参数',selected.parameters]] as const" :key="heading">
                    <h3>{{ heading }}</h3>
                    <p v-if="!Object.keys(data).length" class="muted">无记录</p>
                    <div v-for="(value,name) in data" :key="name" class="diag-value"><code>{{ name }}</code><span>{{ value??'—' }}</span></div>
                  </section>
                </div>
                <p v-if="problem||selected.artifact_missing" class="diag-error">{{ problem||'阶段点云文件缺失或超过预览上限' }}</p>
                <nav v-if="selected.cloud&&selected.inputCloud" class="diag-tabs" aria-label="阶段点云">
                  <button :aria-pressed="cloudKind==='input'" @click="cloudKind='input'">阶段输入</button>
                  <button :aria-pressed="cloudKind==='output'" @click="cloudKind='output'">阶段输出</button>
                </nav>
                <CloudPreview v-if="selected.cloud||selected.inputCloud" :points="cloud" :title="(chosenCloudKind==='input'?'阶段输入 · ':'阶段输出 · ')+selected.coordinate_frame"/>
              </div>
            </div>
          </template>
        </template>
        <div v-if="native" class="diag-detail">
          <h3>SLAM3D 原生日志</h3>
          <p class="muted">显示最近 {{ native.samples.length }} / {{ native.total }} 条。按程序记录顺序排列。</p>
          <div v-if="nativeMetrics.length" class="metric-charts">
            <section v-for="[name,values] in nativeMetrics" :key="name"><h3>{{ name }}</h3><Sparkline :values="values"/></section>
          </div>
          <details><summary>展开原始行</summary><pre class="inspector-log">{{ native.samples.map(s=>'L'+s.line+'  '+s.text).join('\n') }}</pre></details>
        </div>
      </section>
    </div>
  </div>
</template>
