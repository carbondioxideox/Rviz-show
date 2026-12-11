<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import {
  ChartNoAxesCombined,
  ChartBar,
  Logs,
  ListFilter,
  ChevronDown,
  ChevronUp,
  SquareTerminal,
} from 'lucide-vue-next'
import {
  api,
  colors,
  states,
  phases,
  direction,
  fmt,
  clock,
  type Attempt,
  type Dataset,
  type Frame,
} from './model'
import Overview from './Overview.vue'
import Terminal from './Terminal.vue'
import { angleLabel } from './loops'
const p = defineProps<{
  data: Dataset
  selected?: Attempt
  frame: Frame
  events: Attempt[]
  groups: Map<number, Attempt[]>
  triggers: Frame[]
  orientation: string
  loggedOnly: boolean
  playing: boolean
}>()
const emit = defineEmits<{ pick: [Attempt]; jump: [number]; direction: [string] }>()
const plugin = p.data.plugins.loop_closure,
  frames = p.data.frames
const tabs = [
  { text: '回环得分', icon: ChartNoAxesCombined },
  { text: '事件列表', icon: ListFilter },
  { text: '原始日志', icon: Logs },
  { text: '回环终端', icon: SquareTerminal },
  { text: '全程概览', icon: ChartBar },
]
const overviewRequested = new URLSearchParams(location.search).get('panel') === 'overview'
const tab = ref(overviewRequested ? 4 : 3),
  expanded = ref(overviewRequested),
  status = ref(''),
  phase = ref('')
const details = ref<{ n: number; text: string }[]>([]),
  error = ref(''),
  list = ref<HTMLElement>()
const filtered = computed(() =>
  p.events.filter(
    (e) => (!status.value || e.status === status.value) && (!phase.value || e.phase === phase.value),
  ),
)
const start = frames[0].time,
  duration = Math.max(1, frames.at(-1)!.time - start)
const positions = new Map(frames.map((f) => [f.id, ((f.time - start) / duration) * 100]))
const scores = computed(() => p.events.filter((e) => e.score != null && positions.has(e.new)))
const gates = computed(() => [
  ...new Set(
    scores.value.filter((e) => e.phase === 'online' && e.threshold != null).map((e) => e.threshold!),
  ),
])
const markers = computed(() =>
  scores.value
    .filter((e) => p.selected?.id !== e.id)
    .concat(p.selected?.score != null ? [p.selected] : []),
)
function setTab(i: number) {
  if (i === 4) expanded.value = true
  else if (tab.value === 4) expanded.value = false
  tab.value = i
}
function showEvents(key: string) {
  status.value = key
  phase.value = ''
  setTab(1)
  if (list.value) list.value.scrollTop = 0
}
function showLogs() {
  tab.value = 2
  expanded.value = true
}
function showTerminal() {
  status.value = ''
  phase.value = ''
  setTab(3)
}
function openEvidence(e: Attempt) {
  emit('pick', e)
  showLogs()
}
defineExpose({ showEvents, showLogs, showTerminal })
watch([() => p.selected?.id, tab], async ([id, t], _, clean) => {
  let active = true
  clean(() => {
    active = false
  })
  details.value = []
  error.value = ''
  if (t === 2 && id != null) {
    try {
      const lines = await (await api(p.data.id + '/evidence/loop_closure/' + id)).json()
      if (active) details.value = lines
    } catch (e) {
      if (active) error.value = String(e)
    }
  }
  await nextTick()
  if (active) list.value?.querySelector('.chosen')?.scrollIntoView({ block: 'center' })
})
</script>
<template>
  <div class="analysis" :class="{ expanded, terminalMode: tab === 3 }">
    <div class="tabs row">
      <button v-for="i in [3, 4, 0, 1, 2]" :class="{ on: tab === i }" @click="setTab(i)">
        <component :is="tabs[i].icon" />{{ tabs[i].text }}
      </button>
      <div class="grow"></div>
      <span class="muted info" v-if="tab === 0 && gates.length === 1">主检门限 {{ fmt(gates[0]) }}</span>
      <span class="muted info" v-if="tab === 3">按关键帧回看 · {{ orientation || '全部方向' }}</span>
      <span class="muted info" v-if="tab === 2">{{ plugin.log }}</span>
      <button :title="expanded ? '缩小面板' : '展开面板'" @click="expanded = !expanded">
        <component :is="expanded ? ChevronDown : ChevronUp" />
      </button>
    </div>
    <div
      v-if="tab === 0"
      class="chart"
      title="横轴为当前关键帧时间。仅显示有得分记录的配准，颜色表示最终状态。"
    >
      <div class="gridline" v-for="v in [1, 0.5, 0]" :style="{ bottom: v * 100 + '%' }">
        <code>{{ v.toFixed(1) }}</code>
      </div>
      <div v-if="gates.length === 1" class="gate" :style="{ bottom: gates[0] * 100 + '%' }"></div>
      <div class="now" :style="{ left: positions.get(frame.id) + '%' }"></div>
      <button
        v-for="e in markers"
        :key="e.id"
        class="spot"
        :class="{ selected: e.id === selected?.id }"
        :style="{
          left: positions.get(e.new) + '%',
          bottom: Math.max(0, Math.min(e.score!, 1)) * 100 + '%',
          color: colors[e.status],
        }"
        :title="'KF ' + e.old + ' → ' + e.new + ' · ' + fmt(e.score) + ' · ' + states[e.status]"
        @click="emit('pick', e)"
      ></button>
      <code v-for="i in 6" class="tick" :style="{ left: (i - 1) * 20 + '%' }">{{
        clock((duration * (i - 1)) / 5).slice(0, 5)
      }}</code>
      <div v-if="!scores.length" class="center muted">暂无可用得分</div>
    </div>
    <template v-else-if="tab === 1">
      <div class="filters row">
        <select v-model="status" aria-label="筛选状态">
          <option value="">全部状态</option>
          <option v-for="(s, k) in states" :value="k">{{ s }}</option>
        </select>
        <select v-model="phase" aria-label="筛选阶段">
          <option value="">全部阶段</option>
          <option v-for="(s, k) in phases" :value="k">{{ s }}</option>
        </select>
        <select
          :value="orientation"
          @change="emit('direction', ($event.target as HTMLSelectElement).value)"
          title="优先采用 FOV 方向差，否则取位姿航向差。同向 ≤ 30°，反向 ≥ 150°。"
          aria-label="筛选方向"
        >
          <option value="">全部方向</option>
          <option v-for="s in ['同向', '反向', '斜向', '未知']">{{ s }}</option>
        </select>
        <span class="muted">{{ filtered.length }} 条</span>
      </div>
      <div class="scroll" ref="list">
        <button
          v-for="e in filtered"
          :key="e.id"
          class="event"
          :class="{ chosen: selected?.id === e.id }"
          @click="emit('pick', e)"
        >
          <code>{{ e.old }} → {{ e.new }}</code
          ><span>{{ phases[e.phase] }}</span
          ><span :title="angleLabel(e)"
            >{{ direction(e) }}{{ e.heading == null && e.yaw != null ? ' · 估算' : '' }}</span
          ><code>{{ fmt(e.score) }}</code
          ><span :style="{ color: colors[e.status] }">{{ states[e.status] }}</span>
        </button>
        <p v-if="!filtered.length" class="muted">没有符合条件的记录</p>
      </div>
    </template>
    <Overview v-else-if="tab === 4" :data="data" />
    <Terminal
      v-else-if="tab === 3"
      :data="data"
      :frame="frame"
      :selected="selected"
      :groups="groups"
      :triggers="triggers"
      :orientation="orientation"
      :logged-only="loggedOnly"
      :playing="playing"
      @jump="emit('jump', $event)"
      @pick="emit('pick', $event)"
      @evidence="openEvidence"
    />
    <div v-else ref="list" class="scroll logs">
      <div v-for="line in details" :class="{ chosen: line.n === selected?.line }">
        <code>{{ line.n }}</code><code>{{ line.text }}</code>
      </div>
      <p v-if="!details.length" class="muted">{{ error || '当前未选中有日志的配准事件' }}</p>
    </div>
  </div>
</template>
