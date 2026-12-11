<script setup lang="ts">
import { reasons, type Dataset } from './model'
const { data } = defineProps<{ data: Dataset }>()
const { events, batches, overview } = data.plugins.loop_closure
const rows = Object.values(batches)
const sum = (key: 'total' | 'entered' | 'accepted') => rows.reduce((n, x) => n + x[key], 0)
const entered = sum('entered')
const measured = events.filter((e) => e.phase !== 'graph')
const accepted = measured.filter((e) => e.match === true).length
const active = events.filter((e) => e.status === 'active').length
const rejected = measured.filter((e) => e.status === 'rejected')
const partial = measured.filter((e) => e.status === 'incomplete' || e.status === 'unknown')
const rollup = overview && rows.length > 0 && overview.verified === rows.length
const counts = new Map<string, number>()
for (const e of rejected)
  counts.set(e.reason || '未提供原因', (counts.get(e.reason || '未提供原因') ?? 0) + 1)
const stats = (rollup ? Object.entries(overview!.counts) : [...counts]).sort((a, b) => b[1] - a[1])
const denominator = rollup ? entered : measured.length
const distances = measured.filter(
  (e) => e.phase === 'online' && e.centerDistance != null && e.stages.ndt?.score != null,
)
const bands = [0, 2, 5, 10].map((min, i, cuts) => {
  const max = cuts[i + 1] ?? Infinity
  const subset = distances.filter((e) => e.centerDistance! >= min && e.centerDistance! < max)
  return {
    label: Number.isFinite(max) ? min + ' – <' + max + ' m' : '≥ ' + min + ' m',
    total: subset.length,
    above: subset.filter((e) => e.stages.ndt.score! > (overview?.ndtLimit ?? Infinity)).length,
  }
})
</script>
<template>
  <div class="overview scroll">
    <div class="facts">
      <div>
        <span>{{ rows.length ? '主检配准' : '配准记录' }}</span><b>{{
          rows.length ? entered : measured.length || '—'
        }}</b
        ><small>{{ rows.length ? '初选 ' + sum('total') + ' 个' : '按输入记录统计' }}</small>
      </div>
      <div>
        <span>{{ rows.length ? '主检通过' : '明确通过' }}</span><b>{{
          rows.length ? sum('accepted') : measured.length ? accepted : '—'
        }}</b
        ><small>{{
          rows.length
            ? '补查通过 ' +
              measured.filter((e) => ['audit', 'save'].includes(e.phase) && e.match).length +
              ' 次'
            : '含已挂起与淘汰'
        }}</small>
      </div>
      <div>
        <span>在线末次有效</span><b>{{ overview?.online?.active ?? '—' }}</b
        ><small>{{ overview?.online ? '日志 #' + overview.online.line : '无优化快照' }}</small>
      </div>
      <div>
        <span>{{ overview?.save ? '保存末次有效' : '明确生效记录' }}</span><b class="green">{{
          overview?.save?.active ?? (measured.length ? active : '—')
        }}</b
        ><small>{{ overview?.save ? '日志 #' + overview.save.line : '按记录状态统计' }}</small>
      </div>
    </div>
    <div class="overviewTitle">
      {{ rollup ? '在线主检拒绝原因' : '逐对拒绝原因' }} · 全方向
      <span
        >· {{ rollup ? rows.length + ' 批汇总' : '仅有明确结果的记录'
        }}{{ overview?.ndtLimit != null ? ' · NDT 上限 ' + overview.ndtLimit : '' }}</span
      >
    </div>
    <div v-for="[reason, count] in stats" :key="reason" class="reasonRow">
      <span :title="reason">{{ reasons[reason] || reason }}</span>
      <div><i :style="{ width: (100 * count) / denominator + '%' }"></i></div>
      <code>{{ count }} / {{ denominator }}</code
      ><code>{{ ((100 * count) / denominator).toFixed(1) }}%</code>
    </div>
    <template v-if="distances.length && overview?.ndtLimit != null">
      <div class="overviewTitle">
        换帧后视场中心距与 NDT 超限
        <span>· 主检 {{ distances.length }} 次有距离和误差记录 · 距离仅用于分组</span>
      </div>
      <div class="bands">
        <div v-for="band in bands" :key="band.label">
          <span>{{ band.label }}</span>
          <code>{{ band.total ? band.above + ' / ' + band.total : '—' }}</code>
        </div>
      </div>
    </template>
    <p v-if="!measured.length" class="muted">没有可核验的配准尝试，不能从轨迹或图边反推检索过程。</p>
    <p v-else class="muted">
      全数据统计，不随方向筛选变化。{{ partial.length ? partial.length + ' 条记录缺少逐对判定。' : ''
      }}{{ rollup ? '批次汇总可覆盖逐对明细中缺少的原因。' : '' }}候选通过比例不能代替回环召回率。
    </p>
  </div>
</template>
<style scoped>
.overview {
  padding: 14px 18px;
  font-size: 12px;
}
.facts {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 10px;
  margin-bottom: 15px;
}
.facts div {
  display: grid;
  border-left: 2px solid #3d5367;
  padding-left: 12px;
}
.facts span {
  color: #c2d0e2;
}
.facts b {
  font: 600 21px var(--mono);
  margin: 4px 0;
}
.facts small,
.overviewTitle span {
  color: var(--dim);
  font-size: 11px;
}
.green {
  color: var(--teal);
}
.overviewTitle {
  font-weight: 600;
  margin: 6px 0;
}
.reasonRow {
  display: grid;
  align-items: center;
  gap: 12px;
  grid-template-columns: 165px 1fr 86px 50px;
  min-height: 25px;
}
.reasonRow span {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  color: #bdccdf;
}
.reasonRow div,
.reasonRow i {
  height: 5px;
  border-radius: 3px;
  background: #2b3747;
}
.reasonRow i {
  display: block;
  background: #78b5ed;
  min-width: 2px;
}
.reasonRow code {
  text-align: right;
  font-size: 12px;
}
.bands {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
}
.bands div {
  background: #192534;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 4px;
  padding: 6px 9px;
  color: #bdccdf;
  border-radius: 4px;
}
.bands code {
  color: #efbd81;
}
.overview p {
  margin-top: 10px;
  font-size: 11px;
}
@media (max-width: 1080px) {
  .reasonRow {
    gap: 5px;
    grid-template-columns: 124px 1fr 70px 46px;
  }
  .facts {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>
