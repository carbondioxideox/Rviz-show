<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { api, clock, fmt, type BagData, type CloudInfo, type ImuPoint, type Topic, type Transform } from './model'
import CloudPreview from './CloudPreview.vue'
import Sparkline from './Sparkline.vue'
const p = defineProps<{ data: BagData }>()
const cloudTopics = p.data.topics.filter(t=>t.type==='sensor_msgs/msg/PointCloud2')
const imuTopics = p.data.topics.filter(t=>t.type==='sensor_msgs/msg/Imu')
const tfTopics = p.data.topics.filter(t=>t.type==='tf2_msgs/msg/TFMessage')
const topic = ref(cloudTopics.find(t=>t.name==='/merged_lidar')?.name || cloudTopics[0]?.name || '')
const imuTopic = ref(imuTopics[0]?.name || '')
const tfTopic = ref(tfTopics.find(t=>t.name==='/tf_static')?.name || tfTopics[0]?.name || '')
const panel = ref<'cloud'|'imu'|'tf'|'messages'>(cloudTopics.length?'cloud':imuTopics.length?'imu':'messages')
const time = ref(0), speed = ref(1), playing = ref(false)
const cloud = shallowRef(new Float32Array(0)), info = shallowRef<CloudInfo>()
const cloudFields = shallowRef<Record<string, Float32Array>>({})
const imu = shallowRef<ImuPoint[]>([]), transforms = shallowRef<Transform[]>([])
const loading = ref(false), error = ref('')
const selectedTopic = ref<Topic>()
const fields: Record<number, string> = {1:'int8',2:'uint8',3:'int16',4:'uint16',5:'int32',6:'uint32',7:'float32',8:'float64'}
const nearest = computed(() => imu.value.reduce<ImuPoint | null>((best, row) =>
  !best || Math.abs(row.offset-time.value) < Math.abs(best.offset-time.value) ? row : best, null))
const resultTime = computed(()=>panel.value==='cloud'?info.value?.offset:nearest.value?.offset)
const totalBytes = Object.values(p.data.files).reduce((a,b)=>a+b,0)
let request: AbortController | undefined
let debounce: ReturnType<typeof setTimeout> | undefined
let timer: ReturnType<typeof setInterval> | undefined

function pause(){playing.value=false;clearInterval(timer)}
function move(delta: number){time.value=Math.max(0,Math.min(p.data.duration,time.value+delta))}
function stepCloud(offset: number | null | undefined) {
  if(offset==null)return
  pause()
  time.value=offset
}
function toggle(){
  if(playing.value)return pause()
  if(time.value>=p.data.duration) time.value=0
  playing.value=true
  timer=setInterval(()=>{
    if(!loading.value)move(.35*speed.value)
    if(time.value>=p.data.duration)pause()
  },350)
}
async function fetchPreview(){
  request?.abort()
  const token=new AbortController()
  request=token
  const moment=time.value
  const tab=panel.value
  if(tab==='messages') {loading.value=false;return}
  const name=tab==='cloud'?topic.value:tab==='imu'?imuTopic.value:tfTopic.value
  if(!name) {loading.value=false;return}
  const query=new URLSearchParams({topic:name,offset:String(moment)})
  if(tab==='cloud') query.set('details','true')
  loading.value=true;error.value=''
  try {
    const response=await api(p.data.id+'/bag/'+tab+'?'+query,undefined,token.signal)
    if (tab==='cloud') {
      const meta=response.headers.get('X-Cloud-Info')
      if(!meta) throw Error('点云详情缺失')
      const detail: CloudInfo=JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(meta),ch=>ch.charCodeAt(0))))
      const samples=new Float32Array(await response.arrayBuffer())
      if(token.signal.aborted)return
      const names=detail.pointDetails ?? []
      const stride=3+names.length
      if(samples.length!==detail.preview*stride)throw Error('点云预览长度不符')
      const columns=names.map(()=>new Float32Array(detail.preview))
      const points=names.length ? new Float32Array(detail.preview*3) : samples
      if(names.length) for(let i=0;i<detail.preview;i++) {
        const row=i*stride, xyz=i*3
        points[xyz]=samples[row]
        points[xyz+1]=samples[row+1]
        points[xyz+2]=samples[row+2]
        for(let j=0;j<columns.length;j++) columns[j][i]=samples[row+3+j]
      }
      cloud.value=points
      cloudFields.value=Object.fromEntries(names.map((name,i)=>[name,columns[i]]))
      info.value=detail
    } else if (tab==='imu') {
      const rows=await response.json()
      if (!token.signal.aborted)imu.value=rows
    } else {
      const rows=await response.json()
      if (!token.signal.aborted)transforms.value=rows
    }
  } catch (cause) {
    if (!token.signal.aborted) error.value=String(cause)
  } finally {
    if (request===token) loading.value=false
  }
}
watch([topic,imuTopic,tfTopic,panel],()=> {
  request?.abort()
  clearTimeout(debounce)
  error.value=''
  cloud.value=new Float32Array(0);cloudFields.value={};info.value=undefined;imu.value=[];transforms.value=[]
  if(panel.value==='tf'||panel.value==='messages') pause()
  void fetchPreview()
})
watch(time,()=>{
  if(panel.value==='cloud'||panel.value==='imu'){
    clearTimeout(debounce);debounce=setTimeout(fetchPreview,95)
  }
})
onMounted(fetchPreview)
onBeforeUnmount(()=>{pause();clearTimeout(debounce);request?.abort()})
function choose(t: Topic){
  selectedTopic.value=t
  if(t.type==='sensor_msgs/msg/PointCloud2'){topic.value=t.name;panel.value='cloud'}
  else if(t.type==='sensor_msgs/msg/Imu'){imuTopic.value=t.name;panel.value='imu'}
  else if(t.type==='tf2_msgs/msg/TFMessage'){tfTopic.value=t.name;panel.value='tf'}
  else panel.value='messages'
}
</script>
<template>
  <div class="diagnostic-workspace bag-workspace">
    <section class="diag-hero">
      <div><div class="diag-kicker">ROS 2 SQLite 录包</div><h1>{{ data.name }}</h1>
        <p class="muted">{{ clock(data.duration*1000) }} · {{ data.topics.length }} 个话题 · {{ (totalBytes/2**30).toFixed(1) }} GiB</p>
      </div>
      <div class="bag-actions">
        <a v-for="run in data.runs" :key="run.directory" class="button primary"
          :href="'/?source='+encodeURIComponent(run.directory)+'&view=stages'" target="_blank" rel="noopener"
          :title="run.version">查看建图结果 · {{ run.algorithm }}</a>
        <span class="diag-badge">只读 · 原始传感器</span>
      </div>
    </section>
    <div class="diag-grid bag-grid">
      <aside class="diag-card topic-list">
        <h2>话题和录制间隔</h2>
        <p class="muted diag-caption">频率和间隔按包内记录时间计算</p>
        <button v-for="t in data.topics" :key="t.name" class="topic-item"
          :class="{on:t.name===(panel==='cloud'?topic:panel==='imu'?imuTopic:panel==='tf'?tfTopic:selectedTopic?.name)}"
          @click="choose(t)">
          <strong>{{ t.name }}</strong>
          <span>{{ t.count.toLocaleString() }} 条<span v-if="t.type!=='tf2_msgs/msg/TFMessage'"> · {{ fmt(t.hz,2) }} Hz</span></span>
          <small>{{ t.type.split('/').at(-1) }} · {{ t.serialization }}</small>
        </button>
        <details><summary>数据文件</summary><p v-for="(bytes,name) in data.files" :key="name"><code>{{ name }}</code> · {{ (bytes/2**30).toFixed(2) }} GiB</p></details>
      </aside>
      <div class="diag-card bag-content">
        <nav class="diag-tabs" aria-label="传感器视图">
          <button :aria-pressed="panel==='cloud'" :disabled="!cloudTopics.length" @click="panel='cloud'">点云</button>
          <button :aria-pressed="panel==='imu'" :disabled="!imuTopics.length" @click="panel='imu'">IMU 曲线</button>
          <button :aria-pressed="panel==='tf'" :disabled="!tfTopics.length" @click="panel='tf'">坐标变换</button>
          <button :aria-pressed="panel==='messages'" @click="panel='messages'">话题统计</button>
        </nav>
        <div v-if="panel==='cloud'||panel==='imu'" class="bag-time">
          <button class="button" @click="toggle">{{ playing ? '暂停' : '播放预览' }}</button>
          <button v-if="panel==='cloud'" class="button" :disabled="loading||info?.previousOffset==null" @click="stepCloud(info?.previousOffset)">上一帧</button>
          <button v-if="panel==='cloud'" class="button" :disabled="loading||info?.nextOffset==null" @click="stepCloud(info?.nextOffset)">下一帧</button>
          <button class="button" aria-label="后退 1 秒" @click="pause(); move(-1)">−1 s</button>
          <button class="button" aria-label="前进 1 秒" @click="pause(); move(1)">+1 s</button>
          <input :value="time" type="range" min="0" :max="data.duration" step="0.001" aria-label="录包时间轴"
            @input="pause(); time=Number(($event.target as HTMLInputElement).value)">
          <input v-model.number.lazy="time" type="number" step="0.1" min="0" :max="data.duration"
            aria-label="跳到秒数" style="width:86px" @change="pause(); time=Math.max(0,Math.min(data.duration,Number(time)||0))">
          <select v-model.number="speed" aria-label="预览速度"><option :value="1">1×</option><option :value="2">2×</option><option :value="5">5×</option></select>
          <code>{{ clock(time*1000) }}</code>
          <small class="muted">{{ loading ? '读取中…' : resultTime==null?'': '实际消息 '+resultTime.toFixed(3)+' s' }}</small>
        </div>
        <p v-if="error" class="diag-error" role="alert">{{ error }} <button class="button" @click="fetchPreview">重试</button></p>
        <template v-if="panel==='cloud'">
          <CloudPreview :points="cloud" :fields="cloudFields" :title="topic" :frame="info?.frame"/>
          <div v-if="info" class="diag-detail">
            <div class="diag-metrics">
              <div><small>坐标系</small><strong>{{ info.frame }}</strong></div>
              <div><small>全量 / 有效 / 绘制</small><strong>{{ info.total }} / {{ info.valid }} / {{ info.preview }}</strong></div>
              <div><small>消息头时刻（ms）</small><code>{{ fmt(info.stamp,3) }}</code></div>
              <div><small>宽 × 高 / 点步长</small><strong>{{ info.width }} × {{ info.height }} / {{ info.pointStep }} B</strong></div>
            </div>
            <table class="diag-table"><thead><tr><th>点字段</th><th>类型</th><th>偏移 / 个数</th><th>原值范围</th></tr></thead>
              <tbody><tr v-for="f in info.fields" :key="f.name"><td>{{ f.name }}</td><td>{{ fields[f.datatype] || f.datatype }}</td>
                <td>{{ f.offset }} / {{ f.count }}</td><td><code>{{ fmt(f.min,5) }} ~ {{ fmt(f.max,5) }}</code></td></tr></tbody>
            </table>
          </div>
        </template>
        <template v-else-if="panel==='imu'">
          <h2>{{ imuTopic }}</h2>
          <p class="muted">所选时刻附近的原始读数 · {{ imu.length }} 条 · 不自动换算单位</p>
          <div class="imu-charts">
            <section v-for="kind in (['gyro','accel'] as const)" :key="kind"><h3>{{ kind==='gyro'?'角速度':'线加速度' }}</h3>
              <div class="imu-row" v-for="(axis,index) in ['X','Y','Z']" :key="axis"><b>{{ axis }}</b>
                <Sparkline :values="imu.map(row=>row[kind][index])" :color="['#74c7f1','#84d9b5','#ffbb85'][index]"/>
                <code>{{ fmt(nearest?.[kind]?.[index],5) }}</code>
              </div>
            </section>
          </div>
          <details v-if="nearest"><summary>最近消息完整字段</summary><pre class="inspector-log">{{ JSON.stringify(nearest,null,2) }}</pre></details>
        </template>
        <template v-else-if="panel==='tf'">
          <h2>{{ tfTopic }}</h2><p class="muted">录包中的原始变换 · 最多预览开头 32 条消息</p>
          <table class="diag-table"><thead><tr><th>父坐标系</th><th>子坐标系</th><th>平移 xyz（m）</th><th>旋转 xyzw</th><th>录包时间</th></tr></thead>
            <tbody><tr v-for="(tf,i) in transforms" :key="i"><td>{{ tf.parent }}</td><td>{{ tf.child }}</td>
              <td><code>{{ tf.xyz.map(v=>v.toFixed(4)).join(' / ') }}</code></td>
              <td><code>{{ tf.xyzw.map(v=>v.toFixed(4)).join(' / ') }}</code></td><td>{{ fmt(tf.offset,3) }} s</td></tr></tbody>
          </table>
        </template>
        <template v-else>
          <h2>话题记录统计</h2>
          <p class="muted">图中每个时间桶绘制最大记录间隔，保留短时长间隔。</p>
          <table class="diag-table"><thead><tr><th>话题</th><th>消息数</th><th>P95 / 最大间隔（ms）</th><th>时间分桶最大间隔</th></tr></thead>
            <tbody><tr v-for="t in data.topics" :key="t.name"><td>{{ t.name }}</td><td>{{ t.count.toLocaleString() }}</td>
              <td><code>{{ fmt(t.p95Gap,2) }} / {{ fmt(t.maxGap,2) }}</code></td><td><Sparkline :values="t.gapSeries"/></td>
            </tr></tbody>
          </table>
        </template>
      </div>
    </div>
  </div>
</template>
<style scoped>
.bag-actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.bag-actions a{text-decoration:none}
</style>
