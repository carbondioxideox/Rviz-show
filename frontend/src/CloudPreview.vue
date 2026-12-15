<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { resetCloudCamera, type CloudCamera, type CloudView, type Point } from './model'

const p = defineProps<{
  points: Float32Array
  title?: string
  fields?: Record<string, Float32Array>
  frame?: string
  comparison?: boolean
  fixedBounds?: [Point, Point]
}>()
const canvas = ref<HTMLCanvasElement>()
const camera = defineModel<CloudCamera>('camera', {default:()=>resetCloudCamera('XY')})
const view = computed({get:()=>camera.value.view,set:(value:CloudView)=>camera.value=resetCloudCamera(value)})
const size = ref(1)
const colorBy = ref(p.comparison ? 'pair_role' : 'z')
const tool = ref<'pick' | 'measure'>('pick')
const distanceLimit = ref<number | ''>('')
const heightMin = ref<number | ''>('')
const heightMax = ref<number | ''>('')
const sensor = ref('')
const picked = ref<number[]>([])
const pickMessage = ref('')
const palette = ['#4d96f3','#55bde9','#55ccdc','#68dfba','#a0e79b','#e4e993','#ffd07a','#f6a473']
const sensorPalette = ['#51ccf3','#ffb658','#bc93ff','#73dfa7','#ed82a4','#c1da83']
const labels: Record<string, string> = { z: '高度 Z', distance: '距点云原点', intensity: '强度', sensor_id: '雷达 ID', ring: '环号', line: '线号', pair_role:'点云来源' }
const projections: Record<Exclude<CloudView,'3D'>, [number, number]> = { XY: [0, 1], XZ: [0, 2], YZ: [1, 2] }
let projected = new Float32Array(0)
let drag: { x: number; y: number; lastX: number; lastY: number; rotate: boolean; moved: boolean } | null = null
let observer: ResizeObserver | undefined
let renderId = 0

const sensors = computed(() => {
  const all = p.fields?.sensor_id
  if (!all) return []
  const ids = new Set<number>()
  for (const value of all) if (Number.isFinite(value) && ids.size < 24) ids.add(value)
  return [...ids].sort((a,b)=>a-b)
})
const availableColors = computed(() => ['z', 'distance', ...Object.keys(p.fields ?? {})])
const finiteInput = (value: number | '') => typeof value === 'number' && Number.isFinite(value)
const badRange = computed(() => (finiteInput(distanceLimit.value) && Number(distanceLimit.value) <= 0) ||
  (finiteInput(heightMin.value) && finiteInput(heightMax.value) && Number(heightMin.value) > Number(heightMax.value)))
const visible = computed(() => {
  const count = p.points.length / 3
  const indexes = new Uint32Array(count)
  const lo = finiteInput(heightMin.value) ? Number(heightMin.value) : -Infinity
  const hi = finiteInput(heightMax.value) ? Number(heightMax.value) : Infinity
  const limit2 = finiteInput(distanceLimit.value) ? Number(distanceLimit.value) ** 2 : Infinity
  const ids = p.fields?.sensor_id
  const min: Point = [Infinity,Infinity,Infinity]
  const max: Point = [-Infinity,-Infinity,-Infinity]
  let n = 0
  if (!badRange.value) for (let k=0;k<count;k++) {
    const i=k*3, x=p.points[i],y=p.points[i+1], z=p.points[i+2]
    if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z) ||
        z<lo || z>hi || x*x+y*y+z*z>limit2 || (sensor.value!=='' && ids?.[k]!==Number(sensor.value))) continue
    indexes[n++]=k
    min[0]=Math.min(min[0],x); min[1]=Math.min(min[1],y); min[2]=Math.min(min[2],z)
    max[0]=Math.max(max[0],x); max[1]=Math.max(max[1],y); max[2]=Math.max(max[2],z)
  }
  return { indexes:indexes.subarray(0,n), min, max }
})

function cloudValue(key:string, index:number) {
  if (key==='z') return p.points[index*3+2]
  if (key==='distance') return Math.hypot(...coordinates(index))
  return p.fields?.[key]?.[index] ?? NaN
}
const paint = computed(() => {
  const key=colorBy.value, ids=visible.value.indexes
  const categorical=key==='sensor_id'||key==='pair_role'
  const values=new Float32Array(ids.length)
  let lo=Infinity, hi=-Infinity
  for(let j=0;j<ids.length;j++){
    const v=cloudValue(key,ids[j])
    values[j]=v
    if (Number.isFinite(v)){lo=Math.min(lo,v);hi=Math.max(hi,v)}
  }
  const indices=new Uint8Array(ids.length)
  for(let j=0;j<ids.length;j++){
    const v=values[j]
    indices[j]=categorical
      ? Number.isFinite(v) ? Math.abs(Math.trunc(v)) % sensorPalette.length : 255
      : Number.isFinite(v) ? Math.min(palette.length-1,Math.floor(Math.max(0,(v-lo)/Math.max(hi-lo,1e-6))*palette.length)) : 255
  }
  return {indices, lo, hi, colors:categorical?sensorPalette:palette}
})

const picks = computed(() => picked.value.map(index => ({
  xyz:coordinates(index),
  fields:Object.entries(p.fields ?? {}).filter(([,values])=>Number.isFinite(values[index])).map(([name,values])=>[labels[name] ?? name,values[index]] as const)
})))
const measurement = computed(() => {
  if(picks.value.length !== 2) return null
  const [a,b]=picks.value.map(row=>row.xyz)
  return Math.hypot(b[0]-a[0],b[1]-a[1],b[2]-a[2])
})
function coordinates(index:number):Point {
  const i=index*3
  return [p.points[i],p.points[i+1],p.points[i+2]]
}

function draw() {
  renderId=0
  const e=canvas.value
  const ctx=e?.getContext('2d')
  if(!e||!ctx)return
  const width=e.clientWidth, height=e.clientHeight
  const dpr=Math.min(window.devicePixelRatio||1,2)
  const pixelsW=Math.max(1,Math.round(width*dpr)), pixelsH=Math.max(1,Math.round(height*dpr))
  if(e.width!==pixelsW)e.width=pixelsW
  if(e.height!==pixelsH)e.height=pixelsH
  ctx.setTransform(dpr,0,0,dpr,0,0)
  ctx.fillStyle='#101c29'
  ctx.fillRect(0,0,width,height)
  const {indexes}=visible.value
  if(!indexes.length || width<48 || height<48) {projected=new Float32Array(0);return}
  const [min,max]=p.fixedBounds ?? [visible.value.min,visible.value.max]
  const c=min.map((low,i)=>low+(max[i]-low)*.5) as Point
  const span=min.map((low,i)=>max[i]-low) as Point
  const {view:mode,zoom,yaw,pitch,pan}=camera.value
  const orbit=mode==='3D'
  const [a,b]=mode==='3D' ? [0,1] : projections[mode]
  const horizontal=orbit?Math.hypot(...span):span[a]
  const vertical=orbit?horizontal:span[b]
  const scale=Math.min((width-36)/Math.max(1,horizontal),(height-44)/Math.max(1,vertical))*zoom
  const sy=Math.sin(yaw),cy=Math.cos(yaw),sp=Math.sin(pitch),cp=Math.cos(pitch)
  const offX=width/2+pan[0]*width,offY=height/2+pan[1]*height
  const grid=10**Math.ceil(Math.log10(34/scale))
  if(!orbit && Number.isFinite(grid) && grid>0) {
    const startX=c[a]-offX/scale
    const startY=c[b]+(offY-height)/scale
    ctx.strokeStyle='#24384d'
    ctx.beginPath()
    const offsetX=((Math.floor(startX/grid)*grid-c[a])*scale+offX)
    const offsetY=offY-((Math.floor(startY/grid)*grid-c[b])*scale)
    for(let x=offsetX;x<=width;x+=grid*scale){ctx.moveTo(x,0);ctx.lineTo(x,height)}
    for(let y=offsetY;y>=0;y-=grid*scale){ctx.moveTo(0,y);ctx.lineTo(width,y)}
    ctx.stroke()
  }
  if(projected.length!==p.points.length)projected=new Float32Array(p.points.length)
  const info=paint.value
  const dotSize=size.value
  let currentBin=-1
  for(let j=0;j<indexes.length;j++) {
    const i=indexes[j]*3
    let x:number,y:number,depth:number
    if (orbit) {
      const dx=p.points[i]-c[0], dy=p.points[i+1]-c[1],dz=p.points[i+2]-c[2]
      const lateral=sy*dx+cy*dy
      x=offX+(cy*dx-sy*dy)*scale
      y=offY-(cp*dz-sp*lateral)*scale
      depth=cp*lateral+sp*dz
    } else {
      x=offX+(p.points[i+a]-c[a])*scale
      y=offY-(p.points[i+b]-c[b])*scale
      depth=p.points[i+3-a-b]
    }
    projected[i]=x; projected[i+1]=y; projected[i+2]=depth
    if (x<0||y<0||x>width||y>height) continue
    const bin=info.indices[j]
    if (currentBin!==bin){
      currentBin=bin
      ctx.fillStyle=info.colors[bin] ?? '#a7b8c8'
    }
    ctx.fillRect(x,y,dotSize,dotSize)
  }
  const active=picked.value.filter(i=>indexes.includes(i))
  ctx.strokeStyle='#f7f2dc'
  ctx.fillStyle='#f7f2dc'
  ctx.lineWidth=1.5
  if(active.length===2){
    const a=active[0]*3,b=active[1]*3
    ctx.beginPath();ctx.moveTo(projected[a],projected[a+1]);ctx.lineTo(projected[b],projected[b+1]);ctx.stroke()
  }
  ctx.font='12px monospace'
  for(let j=0;j<active.length;j++){
    const i=active[j]*3,x=projected[i],y=projected[i+1]
    ctx.beginPath();ctx.arc(x,y,5,0,2*Math.PI);ctx.stroke()
    ctx.fillText(String.fromCharCode(65+j),x+8,y-7)
  }
  if (Number.isFinite(grid)) {
    ctx.fillStyle='#c2d8eb'
    ctx.fillText(orbit?'3D 正交投影':mode+' · '+grid+' m 网格',12,height-14)
  }
}

function schedule() { if (!renderId) renderId=requestAnimationFrame(draw) }
function clearPicks() {picked.value=[];pickMessage.value=''}
function reset() {camera.value=resetCloudCamera(view.value)}
function zoomBy(by:number) {camera.value={...camera.value,zoom:Math.max(.2,Math.min(30,camera.value.zoom*by))}}
function clearFilters(){distanceLimit.value='';heightMin.value='';heightMax.value='';sensor.value='';reset()}
function wheel(event:WheelEvent) {zoomBy(event.deltaY>0?.84:1.19)}
function down(event:PointerEvent) {
  if(event.button!==0 && event.button!==2)return
  canvas.value?.setPointerCapture(event.pointerId)
  drag={x:event.clientX,y:event.clientY,lastX:event.clientX,lastY:event.clientY,
        rotate:view.value==='3D' && event.button===0 && !event.shiftKey,moved:false}
}
function move(event:PointerEvent){
  if(!drag||!canvas.value)return
  if(Math.hypot(event.clientX-drag.x,event.clientY-drag.y)>4)drag.moved=true
  if(!drag.moved)return
  const dx=event.clientX-drag.lastX,dy=event.clientY-drag.lastY
  const current=camera.value
  if(drag.rotate){camera.value={...current,yaw:current.yaw+dx*.01,pitch:Math.max(-1.56,Math.min(1.56,current.pitch+dy*.01))}}
  else{camera.value={...current,pan:[current.pan[0]+dx/canvas.value.clientWidth,current.pan[1]+dy/canvas.value.clientHeight]}}
  drag.lastX=event.clientX;drag.lastY=event.clientY;schedule()
}
function up(event:PointerEvent){
  const gesture=drag
  drag=null
  if(!gesture||gesture.moved||event.button!==0||!canvas.value)return
  if(renderId){cancelAnimationFrame(renderId);draw()}
  const box=canvas.value.getBoundingClientRect()
  const x=event.clientX-box.left,y=event.clientY-box.top
  let winner:number|undefined, best=11**2, bestDepth=-Infinity
  for(const index of visible.value.indexes) {
    const i=index*3
    if(i>=projected.length)break
    const dx=projected[i]-x,dy=projected[i+1]-y,d=dx*dx+dy*dy
    if(d<best||(d===best&&projected[i+2]>bestDepth)){
      winner=index;best=d;bestDepth=projected[i+2]
    }
  }
  if(winner===undefined){pickMessage.value='未选中预览点，可放大后再点选。';return}
  pickMessage.value=''
  picked.value=tool.value==='pick'||picked.value.length>=2 ? [winner] : [...picked.value,winner]
}
watch([() => p.points,() => p.fields],()=>{
  if(!availableColors.value.includes(colorBy.value))colorBy.value='z'
  if(sensor.value!==''&&!sensors.value.includes(Number(sensor.value)))sensor.value=''
  clearPicks()
  schedule()
})
watch([distanceLimit,heightMin,heightMax,sensor,tool],clearPicks)
watch([camera,size,colorBy,visible,picked,()=>p.fixedBounds],schedule)
onMounted(()=>{observer=new ResizeObserver(schedule);if(canvas.value)observer.observe(canvas.value);schedule()})
onBeforeUnmount(()=>{observer?.disconnect();cancelAnimationFrame(renderId)})
</script>

<template>
  <div class="preview" :class="{comparison}">
    <div class="preview-toolbar">
      <strong>{{ title || '点云查看器' }}</strong>
      <span v-if="frame" class="muted">{{ frame }}</span>
      <div class="grow"></div>
      <label>视角 <select v-model="view" aria-label="投影平面">
        <option value="XY">XY 俯视</option><option value="XZ">XZ 正视</option><option value="YZ">YZ 侧视</option><option value="3D">3D 旋转</option>
      </select></label>
      <label>颜色 <select v-model="colorBy" aria-label="点云着色">
        <option v-for="key in availableColors" :key="key" :value="key">{{ labels[key] || key }}</option>
      </select></label>
      <label>点大小 <input v-model.number="size" type="range" min="1" max="4" step="0.5"></label>
      <button class="button" aria-label="放大点云" @click="zoomBy(1.25)">＋</button>
      <button class="button" aria-label="缩小点云" @click="zoomBy(.8)">−</button>
      <button class="button" @click="reset">复位</button>
    </div>
    <div class="preview-viewport">
      <canvas ref="canvas" aria-label="点云投影" @wheel.prevent="wheel" @pointerdown="down" @pointermove="move"
        @pointerup="up" @pointercancel="drag=null" @lostpointercapture="drag=null" @contextmenu.prevent></canvas>
      <p v-if="!visible.indexes.length" class="preview-empty">
        {{ badRange ? '距离须为正数，高度下限须不大于上限。' : points.length ? '该范围内没有预览点' : '此处没有可绘制的点云' }}
      </p>
    </div>
    <div class="preview-controls">
      <div class="preview-toolbar">
        <button class="button" :aria-pressed="tool==='pick'" @click="tool='pick'">点选</button>
        <button class="button" :aria-pressed="tool==='measure'" @click="tool='measure'">两点测距</button>
        <button v-if="picked.length" class="button" @click="clearPicks">清除选点</button>
        <div class="grow"></div>
        <span class="muted">可见 {{ visible.indexes.length.toLocaleString() }} / {{ (points.length/3).toLocaleString() }} 个预览点</span>
        <template v-if="comparison && colorBy==='pair_role'">
          <span class="sensor-legend"><i :style="{background:sensorPalette[0]}"></i>历史目标</span>
          <span class="sensor-legend"><i :style="{background:sensorPalette[1]}"></i>查询源</span>
        </template>
        <template v-if="colorBy==='sensor_id'">
          <span v-for="id in sensors" :key="id" class="sensor-legend">
            <i :style="{background:sensorPalette[Math.abs(Math.trunc(id))%sensorPalette.length]}"></i>ID {{ id }}
          </span>
        </template>
      </div>
      <div v-if="!comparison" class="preview-toolbar">
        <label v-if="sensors.length">筛选雷达 <select v-model="sensor" aria-label="雷达来源">
          <option value="">全部</option><option v-for="id in sensors" :key="id" :value="String(id)">ID {{ id }}</option>
        </select></label>
        <label>最大距离（m） <input v-model.number="distanceLimit" aria-label="最大距离" type="number" min="0.1" step="1" placeholder="不限"></label>
        <label>高度下限（m） <input v-model.number="heightMin" aria-label="高度下限" type="number" step="0.2" placeholder="不限"></label>
        <label>高度上限（m） <input v-model.number="heightMax" aria-label="高度上限" type="number" step="0.2" placeholder="不限"></label>
        <button class="button" @click="clearFilters">清除筛选</button>
      </div>
      <div class="preview-readout" aria-live="polite">
        <div class="muted">{{ view==='3D' ? '拖动旋转，右键或 Shift 拖动平移' : '拖动平移' }} · 滚轮缩放 · 点击选取最近的预览点</div>
        <div v-for="(pick,i) in picks" :key="i"><strong>{{ i ? 'B' : 'A' }}</strong>
          <code>XYZ {{ pick.xyz.map(v=>v.toFixed(3)).join(' / ') }} m</code>
          <span v-for="[name,v] in pick.fields" :key="name">{{ name }} {{ Number(v.toFixed(2)) }}</span>
        </div>
        <div v-if="measurement!==null">三维距离 <strong>{{ measurement.toFixed(3) }} m</strong></div>
        <div v-else-if="tool==='measure'&&!pickMessage" class="muted">{{ picks.length ? '请点击第二个点' : '请依次点击两个点' }}</div>
        <div v-if="pickMessage" class="muted">{{ pickMessage }}</div>
      </div>
    </div>
  </div>
</template>
<style scoped>
.preview{min-width:0;background:#101c29;border:1px solid #2b3e50;border-radius:8px;overflow:hidden}
.preview-toolbar{display:flex;gap:9px;align-items:center;padding:7px 10px;flex-wrap:wrap;background:#142433}
.preview-toolbar label{display:inline-flex;gap:5px;align-items:center;font-size:12px}
.preview-toolbar input[type=range]{width:64px}
.preview-toolbar input[type=number]{width:65px}
.preview-toolbar .button[aria-pressed=true]{border-color:#549890;color:#a0ead9}
.preview-viewport{position:relative;height:clamp(300px,52vh,660px)}
.comparison .preview-viewport{height:clamp(290px,43vh,490px)}
.preview-viewport canvas{display:block;position:static;width:100%;height:100%;touch-action:none;cursor:grab}
.preview-empty{position:absolute;inset:0;display:grid;place-items:center;color:#a7bcce;pointer-events:none}
.preview-readout{display:grid;gap:4px;padding:7px 10px;font-size:12px;border-top:1px solid #2b3e50}
.preview-readout strong,.preview-readout code,.preview-readout span{margin-inline-end:8px}
.sensor-legend{display:inline-flex;align-items:center;gap:4px;white-space:nowrap}
.sensor-legend i{width:9px;height:9px;border-radius:50%}
</style>
