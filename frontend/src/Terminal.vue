<script setup lang="ts">
import { computed, ref, watch, nextTick } from 'vue'
import { ChevronLeft, ChevronRight, ScrollText } from 'lucide-vue-next'
import { angleLabel, outcome, progression, trace } from './loops'
import { clock, colors, phases, reasons, type Frame, type Dataset, type Attempt } from './model'
const p = defineProps<{
  data: Dataset
  frame: Frame
  selected?: Attempt
  groups: Map<number, Attempt[]>
  triggers: Frame[]
  orientation: string
  loggedOnly: boolean
  playing: boolean
}>()
const emit = defineEmits<{ pick: [Attempt]; jump: [number]; evidence: [Attempt] }>()
const plugin = p.data.plugins.loop_closure
const batch = computed(() => plugin.batches[p.frame.id])
const current = computed(() => p.groups.get(p.frame.id) ?? [])
const prior = computed(() => p.triggers.filter((f) => f.time < p.frame.time))
const following = computed(() => p.triggers.find((f) => f.time > p.frame.time))
const scroll = ref<HTMLElement>()
const recent = computed(() =>
  prior.value.slice(-12).flatMap((f) => (p.groups.get(f.id) ?? []).map((e) => ({ f, e }))),
)
const noEvent = computed(() => {
  const search=plugin.searches?.[p.frame.id]
  if (search?.status === 'skipped') return '跳过候选检索 · ' + (reasons[search.reason] ?? search.reason)
  if (search?.status === 'empty') return '候选检索完成 · 没有保留候选'
  if (p.data.format === 'tum')
    return plugin.events.some((e) => e.new === p.frame.id)
      ? '本帧记录已被筛选。'
      : '未提供本帧的回环记录，无法推断检索过程。'
  if (!plugin.log) return '未载入运行日志，无法判断是否触发主检。'
  if (plugin.events.some((e) => e.new === p.frame.id)) return '本帧有记录，当前方向或来源筛选未命中。'
  if (batch.value) return '本帧仅有批次汇总，缺少配准明细。'
  if (search?.status === 'selected') return '已有入选候选，该筛选下未见逐对结果。'
  return '本帧未见主检记录，无法确认是否执行了检索。'
})
watch(
  [() => p.frame.id, () => p.selected?.id, () => p.groups],
  async () => {
    await nextTick()
    const el = scroll.value
    if (!el) return
    const row =
      el.querySelector<HTMLElement>('.currentLine.chosen') ??
      el.querySelector<HTMLElement>('.currentLine')
    el.scrollTop = row ? row.offsetTop : el.scrollHeight
  },
  { immediate: true },
)
</script>
<template>
  <div class="console">
    <div class="consoleTitle row">
      <strong><i class="dot"></i>{{ playing ? '回放' : '离线' }} · KF {{ frame.id }}</strong>
      <span v-if="batch" :title="'主检汇总来自第 ' + batch.line + ' 行，不受方向筛选影响'"
        >整帧主检　候选 {{ batch.total }}　配准 {{ batch.entered }}　通过 {{ batch.accepted }}</span
      >
      <span v-else-if="current.length">{{
        data.format === 'tum' ? '通用记录 · ' + current.length + ' 条' : '未见主检汇总'
      }}</span>
      <div class="grow"></div>
      <button :disabled="!prior.length" @click="emit('jump', prior.at(-1)!.id)" title="上一处配准">
        <ChevronLeft />上一处
      </button>
      <button :disabled="!following" @click="emit('jump', following!.id)" title="下一处配准">
        下一处<ChevronRight />
      </button>
    </div>
    <div ref="scroll" class="consoleBody" role="log" aria-live="off" aria-label="离线回环终端">
      <button class="past" v-for="{ f, e } in recent" :key="e.id" @click="emit('pick', e)">
        <code>{{ clock(f.time - data.frames[0].time) }}</code><span
          >{{ phases[e.phase] }} · {{ e.old }} → {{ e.new }}</span
        ><span>{{ angleLabel(e) }}</span
        ><span>{{ outcome(e) }}</span>
      </button>
      <div v-if="!current.length" class="emptyLine">{{ noEvent }}</div>
      <div
        v-for="e in current"
        :key="e.id"
        class="currentLine"
        :class="{ chosen: e.id === selected?.id }"
      >
        <button class="readout" :title="'选择 KF ' + e.old + ' → ' + e.new" @click="emit('pick', e)">
          <span
            ><b>KF {{ e.old }} → {{ e.new }}</b
            >　<strong>{{ angleLabel(e) }}</strong
            >　<span :style="{ color: colors[e.match ? 'passed' : e.status] }">{{
              outcome(e)
            }}</span></span
          >
          <span class="descr">{{ trace(e) }}</span>
          <span v-if="e.history.length" :style="{ color: colors[e.status] }"
            >约束历程　{{ progression(e) }}</span
          >
        </button>
        <button
          v-if="e.lines.length"
          class="lineLink"
          title="查看本次配准的原始日志"
          @click="emit('evidence', e)"
        >
          <ScrollText />#{{ e.line ?? e.lines[0] }}
        </button>
      </div>
    </div>
  </div>
</template>
