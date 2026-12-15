<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { Box, Focus, LocateFixed, Plus, Minus, ArrowLeft, Mouse, LoaderCircle } from 'lucide-vue-next'
import * as T from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { api, colors, type Frame, type Attempt, type Dataset, type Layers } from './model'

const p = defineProps<{
  data: Dataset
  frame: Frame
  selected?: Attempt
  layers: Layers
  events: Attempt[]
  triggers: Frame[]
  orientation: string
  loggedOnly: boolean
  enabled: boolean
  size: number
  opacity: number
  compare: boolean
}>()
const emit = defineEmits<{ pick: [Attempt]; jump: [number]; back: [] }>()
const poseLabel = p.data.format === 'tum' ? '输入轨迹' : '最终图'
const host = ref<HTMLDivElement>(),
  base = ref<HTMLCanvasElement>(),
  hud = ref<HTMLCanvasElement>()
const view = ref('三维'),
  count = ref(0),
  problem = ref(''),
  loading = ref(false)
const positions = new Map(p.data.frames.map((f) => [f.id, new T.Vector3(...f.p)]))
const nodes = [...positions.values()],
  bounds = new T.Box3().setFromPoints(nodes)
const center = bounds.getCenter(new T.Vector3()),
  span = bounds.getSize(new T.Vector3())
const world = new T.Scene(),
  camera = new T.OrthographicCamera(-1, 1, 1, -1, 0.01, 10000)
camera.up.set(0, 0, 1)
let renderer: T.WebGLRenderer | undefined, controls: OrbitControls, resize: ResizeObserver
let w = 0,
  h = 0,
  dpr = 1,
  dirty = 0,
  disposed = false,
  sequence = 0
let down = [0, 0],
  overlay: CanvasRenderingContext2D
const cpu = ref(false)
const clouds: T.Points<T.BufferGeometry, T.PointsMaterial>[] = []
const hits: { a: T.Vector3; b: T.Vector3; e: Attempt }[] = []
let points: T.Vector3[] = []
const pointById = new Map<number, T.Vector3>()
const tiers = ['#465eb9', '#5485e1', '#4cacff', '#48d4ea', '#54e7be', '#a5efaa', '#ffe294', '#ffa765']
const palette = Array.from({ length: 256 }, (_, i) => {
  const n = (i / 255) * (tiers.length - 1),
    a = Math.floor(n)
  return new T.Color(tiers[a]).lerp(new T.Color(tiers[Math.min(a + 1, 7)]), n - a)
})
function project(v: T.Vector3) {
  const s = v.clone().project(camera)
  return s.set(((s.x + 1) * w) / 2, ((1 - s.y) * h) / 2, 0)
}
function schedule() {
  if (!dirty && !disposed) dirty = requestAnimationFrame(draw)
}
function zoom(scale: number) {
  camera.zoom = T.MathUtils.clamp(camera.zoom * scale, controls.minZoom, controls.maxZoom)
  camera.updateProjectionMatrix()
  schedule()
}
function fit(mode = '三维', focus = false) {
  view.value = mode
  const a = positions.get(p.frame.id)!,
    b = p.selected && positions.get(p.selected.old)
  const local = focus || p.compare
  const target = local ? (b ? b.clone().lerp(a, 0.5) : a) : center.clone()
  if (!local) target.z += 0.6
  controls.target.copy(target)
  const longY = span.y >= span.x
  const dir =
    mode === '俯视'
      ? new T.Vector3(0, -0.00001, 1)
      : new T.Vector3(longY ? 1 : 0.54, longY ? -0.54 : -1, 1.02)
  camera.position.copy(target).addScaledVector(dir.normalize(), Math.max(120, span.length() * 2))
  camera.far = Math.max(10000, span.length() * 5)
  camera.zoom = 1
  camera.updateProjectionMatrix()
  controls.update()
  camera.updateMatrixWorld()
  const box = new T.Box3().setFromPoints(nodes.map(project))
  const size = box.getSize(new T.Vector3())
  const ratio = local
    ? Math.min(w, h) / Math.max(p.compare ? 14 : 10, b ? b.distanceTo(a) * 1.9 : 0)
    : Math.min((w * 0.745) / Math.max(5, size.x), (h * 0.65) / Math.max(5, size.y), Math.min(w, h) / 12)
  zoom(ratio)
}
function layout() {
  w = Math.max(1, host.value!.clientWidth)
  h = Math.max(1, host.value!.clientHeight)
  dpr = Math.min(2, window.devicePixelRatio || 1)
  for (const el of [hud.value!, base.value!]) {
    el.width = w * dpr
    el.height = h * dpr
  }
  renderer?.setPixelRatio(dpr)
  renderer?.setSize(w, h, false)
  camera.left = -w / 2
  camera.right = w / 2
  camera.top = h / 2
  camera.bottom = -h / 2
  camera.updateProjectionMatrix()
  schedule()
}
function clearClouds() {
  for (const o of clouds) {
    world.remove(o)
    o.geometry.dispose()
    o.material.dispose()
  }
  clouds.length = 0
  count.value = 0
}
async function fetchCloud(key: string, signal?: AbortSignal) {
  const res = await api(p.data.id + '/cloud/' + key, undefined, signal)
  return new Float32Array(await res.arrayBuffer())
}
function addCloud(array: Float32Array, frame?: Frame, color?: string) {
  const g = new T.BufferGeometry(),
    positions = new T.BufferAttribute(array, 3)
  g.setAttribute('position', positions)
  if (frame) {
    const q = new T.Quaternion().fromArray(frame.q).normalize()
    g.applyQuaternion(q)
    g.translate(frame.p[0], frame.p[1], frame.p[2])
  } else {
    const rgb = new Float32Array(array.length)
    for (let i = 0; i < array.length; i += 3) {
      const z = (array[i + 2] - bounds.min.z + 1.3) / 7.2
      palette[Math.round(T.MathUtils.clamp(z, 0, 1) * 255)].toArray(rgb, i)
    }
    g.setAttribute('color', new T.BufferAttribute(rgb, 3))
  }
  const m = new T.PointsMaterial({
    color: color ?? '#ffffff',
    vertexColors: !color,
    sizeAttenuation: false,
    transparent: true,
    depthWrite: false,
  })
  const obj = new T.Points(g, m)
  clouds.push(obj)
  world.add(obj)
  count.value += positions.count
}
let map: Float32Array | undefined
let cloudRequest: AbortController | undefined
async function load() {
  cloudRequest?.abort()
  const request = new AbortController()
  cloudRequest = request
  const ticket = ++sequence
  clearClouds()
  problem.value = ''
  loading.value = true
  schedule()
  try {
    if (p.compare && p.selected) {
      const from = p.data.frames.find((f) => f.id === p.selected!.old),
        to = p.frame
      if (!from?.cloud || !to.cloud) throw Error('缺少单帧点云')
      const pair = await Promise.all([fetchCloud(String(from.id), request.signal), fetchCloud(String(to.id), request.signal)])
      if (ticket !== sequence) return
      addCloud(pair[0], from, '#ffad55')
      addCloud(pair[1], to, '#53ebf8')
    } else if (p.data.globalMap && p.layers.map) {
      map ??= await fetchCloud('global', request.signal)
      if (ticket !== sequence) return
      addCloud(map)
    }
  } catch (err) {
    if (ticket === sequence) problem.value = String(err)
  } finally {
    if (ticket === sequence) {
      loading.value = false
      schedule()
    }
  }
}
// The same camera drives both point rendering and the pixel-accurate picking overlay.
function drawFallback() {
  const ctx = base.value!.getContext('2d')!
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, w, h)
  const v = new T.Vector3(),
    m = new T.Matrix4().multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse)
  for (const o of clouds) {
    const a = o.geometry.getAttribute('position'),
      size = o.material.size
    ctx.globalAlpha = o.material.opacity
    const bins = Array.from({ length: 32 }, () => [] as number[])
    for (let i = 0; i < a.count; i++) {
      v.fromBufferAttribute(a, i)
      const k = Math.round(T.MathUtils.clamp((v.z - bounds.min.z + 1.3) / 7.2, 0, 1) * 31)
      v.applyMatrix4(m)
      if (Math.abs(v.x) <= 1 && Math.abs(v.y) <= 1)
        bins[k].push(((1 + v.x) * w) / 2, ((1 - v.y) * h) / 2)
    }
    bins.forEach((a, k) => {
      ctx.fillStyle = p.compare ? o.material.color.getStyle() : palette[k * 8].getStyle()
      for (let i = 0; i < a.length; i += 2) ctx.fillRect(a[i], a[i + 1], size, size)
    })
  }
}
function line(a: T.Vector3, b: T.Vector3, c: string, width = 1) {
  overlay.beginPath()
  overlay.moveTo(a.x, a.y)
  overlay.lineTo(b.x, b.y)
  overlay.strokeStyle = c
  overlay.lineWidth = width
  overlay.stroke()
}
function dot(v: T.Vector3, r: number, c: string) {
  overlay.fillStyle = c
  overlay.beginPath()
  overlay.arc(v.x, v.y, r, 0, Math.PI * 2)
  overlay.fill()
}
function grid() {
  const step = 10 ** Math.floor(Math.log10(70 / camera.zoom))
  const gap = step * camera.zoom < 14 ? step * 5 : step * camera.zoom < 27 ? step * 2 : step
  const origin = controls.target.clone().divideScalar(gap).round().multiplyScalar(gap)
  origin.z = bounds.min.z - 0.75
  const n = Math.min(130, Math.ceil((w + h) / gap / camera.zoom) * 2)
  for (let i = -n; i <= n; i++) {
    const c = i % 5 === 0 ? '#87a7be27' : '#7f9eb81a'
    const pt = (x: number, y: number) => project(origin.clone().add(new T.Vector3(x * gap, y * gap, 0)))
    line(pt(i, n), pt(i, -n), c)
    line(pt(n, i), pt(-n, i), c)
  }
}
function arc(e: Attempt, selected = false) {
  const a = pointById.get(e.old),
    b = pointById.get(e.new)
  if (!a || !b) return
  const c = colors[e.status],
    mid = a.clone().lerp(b, 0.5)
  mid.y -= Math.min(95, Math.max(28, a.distanceTo(b) * 0.52))
  const curve = new T.QuadraticBezierCurve(
    new T.Vector2(a.x, a.y),
    new T.Vector2(mid.x, mid.y),
    new T.Vector2(b.x, b.y),
  )
  let prev = a
  for (const v of curve.getPoints(14).slice(1)) {
    const next = new T.Vector3(v.x, v.y, 0)
    hits.push({ a: prev, b: next, e })
    prev = next
  }
  overlay.beginPath()
  overlay.moveTo(a.x, a.y)
  overlay.quadraticCurveTo(mid.x, mid.y, b.x, b.y)
  if (selected || e.match) {
    overlay.strokeStyle = '#07121dd9'
    overlay.lineWidth = selected ? 5 : 3.6
    overlay.stroke()
  }
  if (selected) overlay.setLineDash([5, 4])
  overlay.strokeStyle = c + (selected ? 'ff' : e.match ? 'df' : '55')
  overlay.lineWidth = selected ? 2.5 : e.match ? 2 : 1
  overlay.stroke()
  overlay.setLineDash([])
}
function label(v: T.Vector3, id: number, color: string, sign: number) {
  if (v.x < 0 || v.y < 0 || v.x > w || v.y > h) return
  const ctx = overlay
  dot(v, 10, color + '35')
  dot(v, 6.3, '#0b1423')
  dot(v, 4.5, color)
  dot(v, 2, 'white')
  const text = 'KF ' + id
  ctx.font = 'bold 12px ui-monospace,monospace'
  const width = ctx.measureText(text).width + 18
  const x = T.MathUtils.clamp(v.x + (sign === 1 ? 24 : -24 - width), 6, w - width - 6)
  const y = T.MathUtils.clamp(v.y + (sign === 1 ? 29 : -72), 6, h - 34)
  const anchor = new T.Vector3(x + width / 2, y + 12, 0)
  line(v, anchor, '#101925cc', 2.5)
  line(v, anchor, color, 1)
  ctx.fillStyle = '#0a151ff5'
  ctx.strokeStyle = color
  ctx.lineWidth = 1.2
  ctx.beginPath()
  ctx.roundRect(x, y, width, 25, 5)
  ctx.fill()
  ctx.stroke()
  ctx.fillStyle = color
  ctx.textAlign = 'left'
  ctx.fillText(text, x + 9, y + 17)
}
function gizmo() {
  const o = new T.Vector3(47, h - 47, 0),
    q = camera.quaternion.clone().invert()
  const axes = [new T.Vector3(1, 0, 0), new T.Vector3(0, 1, 0), new T.Vector3(0, 0, 1)]
  overlay.font = 'bold 10px monospace'
  overlay.textAlign = 'center'
  axes.forEach((a, i) => {
    a.applyQuaternion(q)
    a.y *= -1
    a.z = 0
    const c = ['#ff7575', '#65db9f', '#69abff'][i]
    line(o, o.clone().addScaledVector(a, 22), c, 1.8)
    const at = o.clone().addScaledVector(a, 31)
    overlay.fillStyle = c
    overlay.fillText('XYZ'[i], at.x, at.y + 4)
  })
  dot(o, 2.5, '#c4d4e6')
  const unit = 10 ** Math.floor(Math.log10(95 / camera.zoom))
  const len = unit * camera.zoom,
    factor = len < 18 ? 5 : len < 36 ? 2 : 1
  const end = w - 22,
    x = end - len * factor,
    y = h - 21
  overlay.fillStyle = '#b6c8d9'
  overlay.fillRect(x, y, end - x, 1)
  for (const k of [x, end]) overlay.fillRect(k, y - 4, 1, 5)
  overlay.fillText(Number((unit * factor).toPrecision(3)) + ' m', (x + end) / 2, y - 8)
}
function draw() {
  dirty = 0
  camera.updateMatrixWorld()
  for (const o of clouds) {
    o.material.size = p.size * (p.compare ? 1.9 : 1)
    o.material.opacity = p.opacity
  }
  if (renderer) renderer.render(world, camera)
  else drawFallback()
  const ctx = overlay
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, w, h)
  ctx.lineJoin = 'round'
  ctx.lineCap = 'round'
  if (p.layers.grid) grid()
  hits.length = 0
  points = nodes.map(project)
  p.data.frames.forEach((f, i) => pointById.set(f.id, points[i]))
  if (!p.compare) {
    if (p.layers.track) {
      ctx.beginPath()
      points.forEach((v) => ctx.lineTo(v.x, v.y))
      ctx.lineWidth = 5
      ctx.strokeStyle = '#101926c9'
      ctx.stroke()
      ctx.lineWidth = 2.35
      ctx.strokeStyle = '#ffbb48'
      ctx.stroke()
    }
    if (p.layers.frames) {
      let last: T.Vector3 | undefined
      for (const v of points)
        if (!last || last.distanceTo(v) > 9) {
          dot(v, 2.15, '#142337')
          dot(v, 1.35, '#fff0ce')
          last = v
        }
    }
    if (p.enabled)
      for (const e of p.events) {
        if (p.layers[e.status] && p.selected?.id !== e.id) arc(e)
      }
    if (p.enabled && (p.orientation || p.loggedOnly)) {
      for (const f of p.triggers) {
        const v = pointById.get(f.id)!
        dot(v, 3.6, '#07191f')
        dot(v, 2.3, '#63f3e4')
      }
    }
    if (p.selected) arc(p.selected, true)
  }
  const now = pointById.get(p.frame.id)!,
    old = p.selected && pointById.get(p.selected.old)
  const sign = old && old.x > now.x ? -1 : 1
  if (old) label(old, p.selected!.old, '#ffbd67', -sign)
  label(now, p.frame.id, '#59f4e2', sign)
  gizmo()
}
function click(e: PointerEvent) {
  if (e.button !== 0 || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4 || p.compare) return
  const v = new T.Vector3(e.offsetX, e.offsetY, 0),
    tmp = new T.Vector3()
  let dist = 8,
    index = -1,
    hit: Attempt | undefined
  if (p.layers.frames)
    points.forEach((pt, i) => {
      const d = pt.distanceTo(v)
      if (d < dist) {
        dist = d
        index = i
      }
    })
  for (const part of hits) {
    const d = new T.Line3(part.a, part.b).closestPointToPoint(v, true, tmp).distanceTo(v)
    if (d < dist) {
      dist = d
      hit = part.e
    }
  }
  if (p.enabled && (p.orientation || p.loggedOnly)) {
    let nearest = 5
    for (const f of p.triggers) {
      const d = pointById.get(f.id)!.distanceTo(v)
      if (d < nearest) {
        nearest = d
        index = p.data.frames.indexOf(f)
        hit = undefined
      }
    }
  }
  if (hit) emit('pick', hit)
  else if (index >= 0) emit('jump', p.data.frames[index].id)
}
function capture() {
  cancelAnimationFrame(dirty)
  draw()
  const el = document.createElement('canvas')
  el.width = base.value!.width
  el.height = base.value!.height
  const ctx = el.getContext('2d')!
  ctx.fillStyle = '#0a1018'
  ctx.fillRect(0, 0, el.width, el.height)
  ctx.drawImage(base.value!, 0, 0)
  ctx.drawImage(hud.value!, 0, 0)
  ctx.scale(dpr, dpr)
  ctx.font = '13px sans-serif'
  ctx.fillStyle = '#dae2ee'
  ctx.fillText(
    p.data.name +
      '  /  ' +
      (p.compare ? '双帧 · ' + poseLabel + '位姿' : poseLabel) +
      '  /  KF ' +
      p.frame.id,
    18,
    27,
  )
  const a = document.createElement('a')
  a.download = 'slam-kf-' + p.frame.id + '.png'
  a.href = el.toDataURL()
  a.click()
}
defineExpose({ capture })
onMounted(() => {
  const gl = base.value!.getContext('webgl2', {
    alpha: true,
    antialias: true,
    preserveDrawingBuffer: true,
  })
  if (gl)
    renderer = new T.WebGLRenderer({
      canvas: base.value!,
      context: gl,
      alpha: true,
      antialias: true,
      preserveDrawingBuffer: true,
    })
  else cpu.value = true
  overlay = hud.value!.getContext('2d')!
  controls = new OrbitControls(camera, hud.value!)
  controls.minZoom = 0.025
  controls.maxZoom = 2100
  controls.maxPolarAngle = Math.PI * 0.99
  controls.addEventListener('change', schedule)
  layout()
  fit()
  load()
  resize = new ResizeObserver(layout)
  resize.observe(host.value!)
})
watch(
  () => [p.compare, p.compare ? p.selected?.id : p.layers.map],
  (_, prior) => {
    load()
    if (p.compare || prior[0] !== p.compare) fit(view.value)
  },
)
watch(() => [p.events, p.orientation, p.loggedOnly], schedule)
watch(() => [p.frame, p.selected, p.enabled, p.layers, p.size, p.opacity], schedule, { deep: true })
onBeforeUnmount(() => {
  cloudRequest?.abort()
  disposed = true
  sequence++
  resize.disconnect()
  cancelAnimationFrame(dirty)
  controls.dispose()
  clearClouds()
  renderer?.dispose()
})
</script>
<template>
  <div class="space" ref="host">
    <canvas ref="base"></canvas>
    <canvas
      ref="hud"
      aria-label="三维点云与轨迹"
      @pointerdown="down = [$event.clientX, $event.clientY]"
      @pointerup="click"
    ></canvas>
    <div class="viewMenu row">
      <div class="seg row">
        <button v-for="v in ['三维', '俯视']" :class="{ on: view === v }" @click="fit(v)">
          <Box v-if="v === '三维'" />{{ v }}
        </button>
      </div>
      <span class="muted viewText" v-if="!compare"
        >{{ count.toLocaleString('en-US') }} 点 · {{ poseLabel }}{{ cpu ? ' · CPU' : '' }}</span
      >
      <button v-else class="button" @click="emit('back')"><ArrowLeft />全图</button>
    </div>
    <div v-if="compare" class="compareNote">
      橙 · 历史帧　青 · 当前帧　|　单帧点云按{{ poseLabel }}位姿叠加
    </div>
    <div class="mapKey" v-if="enabled && !compare && (orientation || loggedOnly)">
      <i class="dot"></i>{{ orientation || '全部方向' }} · {{ triggers.length }} 个配准帧{{
        loggedOnly ? ' · 仅 FOV' : ''
      }}
    </div>
    <div class="tools">
      <button title="重置视角" @click="fit()"><Focus /></button>
      <button title="聚焦选中帧" @click="fit(view, true)"><LocateFixed /></button>
      <button title="放大" @click="zoom(1.35)"><Plus /></button>
      <button title="缩小" @click="zoom(1 / 1.35)"><Minus /></button>
    </div>
    <div class="hint row"><Mouse />左键旋转<span>·</span>右键平移<span>·</span>滚轮缩放</div>
    <div class="center notice" v-if="loading || problem">
      <LoaderCircle v-if="loading" class="spinner" />{{ problem || '读取点云…' }}
    </div>
  </div>
</template>
