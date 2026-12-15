<script setup lang="ts">
import { computed, onUnmounted, reactive, ref, watch } from 'vue'
import {
  Database,
  Layers3,
  Waypoints,
  Grid2x2,
  Route,
  Scan,
  Eye,
  EyeOff,
  SlidersHorizontal,
  Orbit,
  ChevronRight,
  SkipBack,
  SkipForward,
  Play,
  Pause,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightOpen,
  PanelRightClose,
} from 'lucide-vue-next'
import { clock, colors, states, type Attempt, type Dataset, type Frame, type Layers } from './model'
import { directions, selectAttempts, groupByFrame, triggerFrames } from './loops'
import Scene from './Scene.vue'
import Inspector from './Inspector.vue'
import Analysis from './Analysis.vue'
const props = defineProps<{ data: Dataset; active: boolean }>()
const emit = defineEmits<{ frame: [Frame] }>()
const {
  frames,
  plugins: { loop_closure: plugin },
} = props.data
const events = plugin.events
const indexes = new Map(frames.map((f, i) => [f.id, i]))
const params = new URLSearchParams(location.search)
const orientation = ref(directions.find((s) => s === params.get('direction')) ?? '')
const loggedOnly = ref(params.get('fov') === '1')
const visible = computed(() => selectAttempts(events, orientation.value, loggedOnly.value))
const byFrame = computed(() => groupByFrame(visible.value))
const triggers = computed(() => triggerFrames(frames, byFrame.value))
const filteredOut = computed(
  () => !attempts.value.length && events.some((e) => e.new === frame.value.id),
)
const summary = computed(() =>
  Object.keys(states)
    .map((key) => ({ key, count: visible.value.filter((e) => e.status === key).length }))
    .filter((s) => s.count),
)
const query = new URLSearchParams(location.search).get('kf') ?? props.data.focus ?? null
const first =
  events.find((e) => query !== null && e.new === Number(query)) ??
  events.find((e) => e.status === 'active') ??
  events[0]
const cursor = ref(
    indexes.get(query === null ? first?.new : Number(query)) ?? indexes.get(first?.new) ?? 0,
  ),
  choice = ref<number | undefined>(first?.id)
const enabled = ref(props.data.format !== 'tum' || events.length > 0),
  left = ref(true),
  right = ref(true),
  compare = ref(false),
  pointSize = ref(1.65),
  opacity = ref(0.78)
const frame = computed(() => frames[cursor.value])
watch(frame, (value) => emit('frame', value), { immediate: true })
const attempts = computed(() => (enabled.value ? (byFrame.value.get(frame.value.id) ?? []) : []))
const selected = computed(() => attempts.value.find((e) => e.id === choice.value) ?? attempts.value[0])
const layers = reactive<Layers>({
  map: props.data.globalMap,
  track: true,
  frames: true,
  grid: true,
  active: true,
  suspended: true,
  suppressed: true,
  pending: true,
  unknown: true,
})
const controls = [
  { key: 'map', label: '全局点云', icon: Scan, color: '#64c9ff' },
  { key: 'track', label: '运动轨迹', icon: Route, color: '#ffbf54' },
  { key: 'frames', label: '关键帧', icon: Waypoints, color: '#c8e7ff' },
  { key: 'grid', label: '参考网格', icon: Grid2x2, color: '#8394ad' },
]
const scene = ref<InstanceType<typeof Scene>>(),
  analysis = ref<InstanceType<typeof Analysis>>()
const playing = ref(false),
  speed = ref(1),
  start = frames[0].time,
  duration = frames.at(-1)!.time - start
const elapsed = ref(frame.value.time - start)
const warning = ref(''),
  kf = ref(String(frame.value.id))
let raf = 0,
  last = 0
function pause() {
  playing.value = false
  cancelAnimationFrame(raf)
}
function selectIndex(i: number, e?: Attempt) {
  cursor.value = Math.min(frames.length - 1, Math.max(i, 0))
  choice.value = e?.id ?? byFrame.value.get(frame.value.id)?.[0]?.id
  elapsed.value = frame.value.time - start
  kf.value = String(frame.value.id)
  warning.value = ''
  if (!selected.value || !frame.value.cloud || !frames[indexes.get(selected.value.old) ?? -1]?.cloud)
    compare.value = false
}
function jump(id: number, e?: Attempt) {
  pause()
  const i = indexes.get(id)
  if (i != null) selectIndex(i, e)
  else {
    warning.value = '找不到该关键帧'
    kf.value = String(frame.value.id)
  }
}
function pick(e: Attempt) {
  jump(e.new, e)
}
function scrub(event: Event) {
  pause()
  seek(Number((event.target as HTMLInputElement).value))
}
function toggleCompare() {
  pause()
  compare.value = !compare.value
}
function seek(ms: number) {
  let low = 0,
    high = frames.length - 1
  while (low < high) {
    const mid = (low + high) >> 1
    if (frames[mid].time - start < ms) low = mid + 1
    else high = mid
  }
  if (low > 0 && frames[low].time - start > ms) low--
  if (low !== cursor.value) selectIndex(low)
  elapsed.value = ms
}
function tick(now: number) {
  const target = Math.min(duration, elapsed.value + (now - last) * speed.value)
  last = now
  seek(target)
  if (target >= duration) {
    pause()
    return
  }
  raf = requestAnimationFrame(tick)
}
function play() {
  if (playing.value) return pause()
  if (cursor.value === frames.length - 1) selectIndex(0)
  compare.value = false
  last = performance.now()
  playing.value = true
  raf = requestAnimationFrame(tick)
}
function step(n: number) {
  pause()
  selectIndex(cursor.value + n)
}
function inspect(status: string) {
  const e = visible.value.find((x) => x.status === status)
  if (e) {
    pick(e)
    analysis.value?.showEvents(status)
  }
}
function filterDirection(value: string, strict = loggedOnly.value, terminal = true) {
  pause()
  orientation.value = value
  loggedOnly.value = strict
  compare.value = false
  if (!attempts.value.length) {
    const target = visible.value.find((e) => e.heading != null) ?? visible.value[0]
    if (target) pick(target)
  }
  if (terminal) analysis.value?.showTerminal()
}
watch(enabled, () => {
  compare.value = false
})
onUnmounted(pause)
defineExpose({ capture: () => scene.value?.capture(), pause, jump })
</script>
<template>
  <main :class="{ noLeft: !left, noRight: !right }">
    <aside v-if="left" class="left">
      <section class="dataset">
        <div class="row title">
          <Database />数据源
          <div class="grow"></div>
          <button title="收起左栏" @click="left = false"><PanelLeftClose /></button>
        </div>
        <div class="file" :title="data.directory">
          <div class="row">
            <i class="dot"></i><strong>{{ data.name }}</strong
            ><span class="tag">{{ data.identity.algorithm }}</span>
          </div>
          <div class="sub">
            {{ frames.length.toLocaleString('en-US') }} 关键帧<span>·</span>{{ clock(duration) }}
          </div>
        </div>
      </section>
      <section>
        <div class="row title"><Layers3 />场景图层</div>
        <button
          class="layer"
          v-for="o in controls"
          :key="o.key"
          :aria-pressed="!!layers[o.key]"
          :disabled="o.key === 'map' && !data.globalMap"
          @click="layers[o.key] = !layers[o.key]"
        >
          <component :is="o.icon" :style="{ color: o.color }" />{{ o.label }}
          <div class="grow"></div>
          <component class="eye" :is="layers[o.key] ? Eye : EyeOff" />
        </button>
      </section>
      <section class="loops">
        <div class="row title">
          <Orbit />{{ plugin.name }}
          <div class="grow"></div>
          <button
            class="switch"
            role="switch"
            aria-label="回环分析"
            :aria-checked="enabled"
            @click="enabled = !enabled"
          >
            <i></i>
          </button>
        </div>
        <template v-if="enabled">
          <div class="directions" aria-label="回环方向">
            <button
              v-for="d in directions.slice(0, 4)"
              :aria-pressed="orientation === d"
              @click="filterDirection(d)"
              :title="
                d === '同向'
                  ? '方向差 ≤ 30°'
                  : d === '反向'
                    ? '方向差 ≥ 150°'
                    : d === '斜向'
                      ? '30° ＜ 方向差 ＜ 150°'
                      : '不限方向'
              "
            >
              {{ d || '全部' }}
            </button>
          </div>
          <div class="directionSummary">
            <label title="只保留有日志方向差的帧对，排除按位姿估算的方向"
              ><input
                type="checkbox"
                :checked="loggedOnly"
                @change="filterDirection(orientation, !loggedOnly)"
              />仅 FOV 日志</label
            ><span>{{ visible.length }} 条</span>
          </div>
          <p v-if="!visible.length && events.length" class="muted">当前筛选无匹配记录</p>
          <div class="layer" v-for="{ key, count } in summary" :key="key">
            <button class="statusRow" :title="'筛选' + states[key]" @click="inspect(key)">
              <i class="stroke" :style="{ color: colors[key] }"></i>{{ states[key] }}
              <div class="grow"></div>
              <span class="num">{{ count }}</span>
            </button>
            <button
              class="eye"
              :title="(layers[key] ? '隐藏' : '显示') + states[key] + '连线'"
              :aria-pressed="!!layers[key]"
              @click="layers[key] = !layers[key]"
            >
              <component :is="layers[key] ? Eye : EyeOff" />
            </button>
          </div>
          <p v-if="!events.length" class="muted">未发现回环记录</p>
        </template>
        <span v-else class="muted">插件已停用</span>
      </section>
      <section>
        <div class="row title"><SlidersHorizontal />点云显示</div>
        <label v-for="key in ['size', 'alpha']" :key="key" class="slider">
          <span>{{ key === 'size' ? '点大小' : '不透明度' }}</span>
          <input
            v-if="key === 'size'"
            v-model.number="pointSize"
            type="range"
            min="0.7"
            max="4"
            step=".05"
          />
          <input v-else v-model.number="opacity" type="range" min=".1" max="1" step=".01" />
          <span class="num">{{
            key === 'size' ? pointSize.toFixed(2) : Math.round(opacity * 100) + '%'
          }}</span>
        </label>
      </section>
      <div class="build" v-if="data.version">
        SLAM3D <code>{{ data.version }}</code>
      </div>
    </aside>
    <div class="stage">
      <div class="viewport">
        <button v-if="!left" class="float restoreLeft" title="展开左栏" @click="left = true">
          <PanelLeftOpen />
        </button>
        <button v-if="!right" class="float restoreRight" title="展开右栏" @click="right = true">
          <PanelRightOpen />
        </button>
        <Scene
          v-if="active"
          ref="scene"
          :data="data"
          :frame="frame"
          :selected="selected"
          :layers="layers"
          :events="visible"
          :orientation="orientation"
          :logged-only="loggedOnly"
          :triggers="triggers"
          :enabled="enabled"
          :size="pointSize"
          :opacity="opacity"
          :compare="compare"
          @jump="jump"
          @pick="pick"
          @back="compare = false"
        />
      </div>
      <div class="transport">
        <div class="row time">
          <button title="上一帧" :disabled="cursor === 0" @click="step(-1)"><SkipBack /></button>
          <button class="play" :title="playing ? '暂停' : '播放'" @click="play">
            <component :is="playing ? Pause : Play" />
          </button>
          <button title="下一帧" :disabled="cursor === frames.length - 1" @click="step(1)">
            <SkipForward />
          </button>
          <select v-model.number="speed" aria-label="播放倍速">
            <option v-for="s in [0.25, 0.5, 1, 2, 4, 8]" :value="s">{{ s }}×</option>
          </select>
          <span class="num stamp"
            >{{ clock(elapsed) }} <span>/ {{ clock(duration) }}</span></span
          >
          <div class="grow"></div>
          <span class="error" v-if="warning">{{ warning }}</span>
          <form class="jump" @submit.prevent="jump(kf.trim() ? Number(kf) : NaN)">
            <span>KF</span
            ><input
              v-model="kf"
              inputmode="numeric"
              aria-label="关键帧编号"
              @focus="($event.target as HTMLInputElement).select()"
            /><button title="跳转关键帧"><ChevronRight /></button>
          </form>
        </div>
        <input
          class="scrub"
          aria-label="时间轴"
          type="range"
          :max="duration"
          min="0"
          :value="elapsed"
          :style="{ '--progress': (elapsed / Math.max(1, duration)) * 100 + '%' }"
          @input="scrub"
        />
      </div>
      <Analysis
        v-if="enabled"
        ref="analysis"
        :events="visible"
        :groups="byFrame"
        :triggers="triggers"
        :orientation="orientation"
        :logged-only="loggedOnly"
        :playing="playing"
        @direction="filterDirection($event, loggedOnly, false)"
        @jump="jump"
        :data="data"
        :selected="selected"
        :frame="frame"
        @pick="pick"
      />
    </div>
    <aside class="right" v-if="right">
      <div class="row title top">
        <Scan />{{ enabled ? '回环检查器' : '关键帧检查器' }}
        <div class="grow"></div>
        <button title="收起右栏" @click="right = false"><PanelRightClose /></button>
      </div>
      <Inspector
        :frame="frame"
        :data="data"
        :attempts="attempts"
        :filtered-out="filteredOut"
        :selected="selected"
        :compare="compare"
        :enabled="enabled"
        @pick="pick"
        @log="analysis?.showLogs()"
        @compare="toggleCompare"
      />
    </aside>
  </main>
</template>
