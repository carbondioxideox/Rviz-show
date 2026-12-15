<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  ArrowRight,
  ScrollText,
  Box,
  GitBranch,
  CircleCheck,
  CircleX,
  CircleDashed,
  ChevronDown,
} from 'lucide-vue-next'
import {
  states,
  phases,
  reasons,
  direction,
  colors,
  fmt,
  api,
  type Attempt,
  type Frame,
  type Dataset,
} from './model'
const p = defineProps<{
  frame: Frame
  data: Dataset
  attempts: Attempt[]
  filteredOut: boolean
  selected?: Attempt
  enabled: boolean
  compare: boolean
}>()
defineEmits<{ pick: [Attempt]; log: []; compare: [] }>()
const e = computed(() => p.selected)
const batch = computed(() =>
  e.value?.phase === 'online' ? p.data.plugins.loop_closure.batches[p.frame.id] : null,
)
const fine = computed(() => e.value?.stages.normal_gated_surfel ?? e.value?.stages.surfel)
const canCompare = computed(
  () => p.frame.cloud && p.data.frames.some((f) => f.id === e.value?.old && f.cloud),
)
const search = computed(() => p.data.plugins.loop_closure.searches?.[p.frame.id])
const searchLog = ref('')
watch(() => p.frame.id, () => (searchLog.value = ''))
async function readSearch() {
  const id = p.frame.id
  try {
    const {n, text} = await (await api(p.data.id + '/search/' + id)).json()
    if (p.frame.id === id) searchLog.value = 'L' + n + '  ' + text
  } catch (error) {
    if (p.frame.id === id) searchLog.value = String(error)
  }
}
</script>
<template>
  <section v-if="search && enabled">
    <div class="row title">候选检索</div>
    <div v-if="search.status === 'skipped'" class="flow">跳过检索 · {{ reasons[search.reason] ?? search.reason }}</div>
    <div v-else-if="search.status === 'empty'" class="flow">检索完成，候选为空</div>
    <div v-else class="flow">候选池 {{ search.eligible ?? '—' }} · 保留 {{ search.kept ?? '—' }}</div>
    <div v-if="search.ids.length" class="flow">保留 KF {{ search.ids.join('、') }}</div>
    <details v-if="search.pool.length">
      <summary class="muted">查看完整初筛池</summary>
      <div class="flow" style="overflow-wrap:anywhere">{{ search.pool.join('、') }}</div>
    </details>
    <button class="button" @click="readSearch">检索日志 L{{ search.line }}</button>
    <pre v-if="searchLog" class="inspector-log">{{ searchLog }}</pre>
  </section>
  <template v-if="e">
    <section class="pair">
      <div class="row">
        <span
          class="muted"
          :title="e.heading != null ? '按日志 FOV 方向差分类' : '未记录 FOV 方向差，按位姿航向差估算'"
          >{{ phases[e.phase] }} · {{ direction(e) }}{{ direction(e) === '未知' ? '' : '回环'
          }}{{ e.heading == null && e.yaw != null ? '（估算）' : '' }}</span
        >
        <div class="grow"></div>
        <span class="badge" :style="{ color: colors[e.status] }"><i></i>{{ states[e.status] }}</span>
      </div>
      <div class="pairNames">
        <div>
          <small>历史帧</small><b>KF {{ e.old }}</b>
        </div>
        <ArrowRight />
        <div>
          <small>当前帧</small><b>KF {{ e.new }}</b>
        </div>
      </div>
      <div v-if="attempts.length > 1" class="choices">
        <button
          v-for="a in attempts"
          :class="{ on: e.id === a.id }"
          @click="$emit('pick', a)"
          :title="phases[a.phase] + ' · ' + states[a.status]"
        >
          KF {{ a.old }}<i :style="{ background: colors[a.status] }"></i>
        </button>
      </div>
      <div
        class="cause"
        v-if="e.reason && e.reason !== 'none'"
        :title="e.reason"
        :style="{ color: colors[e.status] }"
      >
        <CircleX v-if="e.status === 'rejected'" /><CircleDashed v-else />{{
          reasons[e.reason] ?? e.reason
        }}
      </div>
    </section>
    <section>
      <div class="row title">配准指标</div>
      <div class="metric">
        <span>FOV 方向差</span><code>{{ fmt(e.heading, 2) }}{{ e.heading != null ? '°' : '' }}</code>
      </div>
      <div class="metric">
        <span>{{ data.format === 'tum' ? '轨迹' : '最终图' }}航向差</span
        ><code>{{ fmt(e.yaw, 2) }}{{ e.yaw != null ? '°' : '' }}</code>
      </div>
      <div
        v-if="e.centerDistance != null"
        class="metric"
        title="日志中的换帧后估计视场中心距离，不代表真实重叠面积"
      >
        <span>换帧后视场中心距</span><code>{{ fmt(e.centerDistance, 2) }} m</code>
      </div>
      <div class="metric">
        <span>重叠预检命中</span><code>{{ e.hit || '—' }}</code>
      </div>
      <div class="metric">
        <span>NDT fitness</span><code>{{ fmt(e.stages.ndt?.score) }}</code>
      </div>
      <div v-if="e.distance != null" class="metric"><span>匹配时水平距离</span><code>{{ fmt(e.distance) }} m</code></div>
      <div v-if="e.heightDifference != null" class="metric"><span>匹配时高度差</span><code>{{ fmt(e.heightDifference) }} m</code></div>
      <div v-if="e.onlineYaw != null" class="metric"><span>匹配时航向差</span><code>{{ fmt(e.onlineYaw, 2) }}°</code></div>
      <div v-if="fine?.metrics?.valid != null" class="metric"><span>细配准有效对应</span><code>{{ fmt(fine.metrics.valid * 100, 1) }}%</code></div>
      <div v-if="fine?.metrics?.rmse != null" class="metric"><span>点面 RMSE</span><code>{{ fmt(fine.metrics.rmse) }} m</code></div>
      <div v-if="fine?.ms != null" class="metric"><span>细配准耗时</span><code>{{ fmt(fine.ms, 1) }} ms</code></div>
      <div v-if="e.score != null" class="score">
        <div class="row">
          匹配得分
          <div class="grow"></div>
          <strong :style="{ color: colors[e.status] }">{{ fmt(e.score, 5) }}</strong><span>
            / {{ fmt(e.threshold) }}</span
          >
        </div>
        <div class="bar">
          <i
            :style="{
              width: Math.max(0, Math.min(1, e.score ?? 0)) * 100 + '%',
              background: colors[e.status],
            }"
          ></i
          ><b v-if="e.threshold != null" :style="{ left: e.threshold * 100 + '%' }"></b>
        </div>
        <div class="row muted">
          <small>0</small>
          <div class="grow"></div>
          <small>{{ e.threshold != null ? '门限 ' + fmt(e.threshold) : '门限未记录' }}</small>
          <div class="grow"></div>
          <small>1</small>
        </div>
      </div>
      <div v-else class="flow">{{ e.entered === false ? '无精配准得分，未进入 NDT' : '无精配准得分记录' }}</div>
    </section>
    <section class="process">
      <div class="row title"><GitBranch />检测过程</div>
      <div v-if="e.phase === 'graph'" class="flow">缺少逐对匹配记录，无法还原配准过程</div>
      <div v-if="batch" class="flow">
        初选 {{ batch.total }} · 进入配准 {{ batch.entered }} · 通过 {{ batch.accepted }}
      </div>
      <div v-if="e.shifts.length" class="flow">
        FOV 换帧 {{ e.shifts.join('、') }} → {{ e.old
        }}<span v-if="e.duplicates">，去重 {{ e.duplicates }}</span>
      </div>
      <div v-if="e.stages.ndt" class="flow">
        NDT
        {{ e.stages.ndt.converged == null ? '收敛状态未知' : e.stages.ndt.converged ? '收敛' : '未收敛'
        }}<span v-if="fine"> · Surfel {{ fine.converged ? '收敛' : '未收敛' }}</span>
      </div>
      <div
        v-if="e.match != null"
        class="flow"
        :style="{ color: e.match ? colors.active : colors[e.status] }"
      >
        {{ e.match ? '匹配通过' : e.status === 'incomplete' ? '该批次无通过记录' : '匹配未通过' }}
      </div>
      <div v-for="s in e.history" :key="s.line" class="flow" :style="{ color: colors[s.status] }">
        {{ s.save ? '保存阶段 · ' : '' }}{{ states[s.status]
        }}<span v-if="s.kept != null"> · 保留 KF {{ s.kept }}</span
        ><span v-if="s.reason"> · {{ reasons[s.reason] || s.reason }}</span>
      </div>
      <div v-if="e.level != null" class="flow">最终图约束 · level {{ e.level }}</div>
      <div class="actions">
        <button class="button" @click="$emit('log')" :disabled="!e.lines.length">
          <ScrollText />{{ data.format === 'tum' ? '原始记录' : '原始日志' }}
        </button>
        <button class="button accent" :disabled="!canCompare" @click="$emit('compare')">
          <Box />{{ compare ? '返回全图' : '双帧点云' }}
        </button>
      </div>
    </section>
  </template>
  <section v-else>
    <h2>KF {{ frame.id }}</h2>
    <p v-if="enabled" class="muted">
      {{
        filteredOut
          ? '本帧有其他方向或来源的记录，已被筛选。'
          : data.plugins.loop_closure.log
            ? '此帧没有可关联的回环明细。'
            : '未提供回环记录，无法判断检索与匹配状态。'
      }}
    </p>
  </section>
  <section>
    <details :open="!e">
      <summary class="row">
        关键帧位姿 · {{ data.format === 'tum' ? '输入轨迹' : '最终图' }}
        <div class="grow"></div>
        <ChevronDown />
      </summary>
      <div class="metric">
        <span>时间戳 (ms)</span><code>{{ frame.time }}</code>
      </div>
      <div v-for="(axis, i) in ['X', 'Y', 'Z']" class="metric">
        <span>{{ axis }} (m)</span><code>{{ fmt(frame.p[i]) }}</code>
      </div>
      <div class="metric">
        <span>航向</span><code>{{ fmt(frame.yaw, 2) }}°</code>
      </div>
      <div class="metric">
        <span>单帧点云</span><CircleCheck v-if="frame.cloud" /><span v-else>缺失</span>
      </div>
    </details>
  </section>
</template>
