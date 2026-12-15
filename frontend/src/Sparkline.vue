<script setup lang="ts">
import { computed } from 'vue'
const p = withDefaults(defineProps<{values: (number | null)[]; color?: string}>(),{color:'#7ae1ce'})
const bounds = computed(() => {
  const v=p.values.filter((x): x is number=>x!=null&&Number.isFinite(x))
  return v.length ? [Math.min(...v),Math.max(...v)] : null
})
const path = computed(() => {
  if(!bounds.value)return ''
  const [lo, hi] = bounds.value
  let open=false
  return p.values.map((v,i)=>{
    if(v==null||!Number.isFinite(v)){open=false;return ''}
    const x=4+232*i/Math.max(1,p.values.length-1)
    const y=hi===lo?27:48-42*(v-lo)/(hi-lo)
    const vertex=(open?'L':'M')+x.toFixed(1)+' '+y.toFixed(1)
    open=true
    return vertex
  }).join(' ')
})
</script>
<template>
  <div v-if="bounds" class="spark">
    <svg width="100%" height="54" viewBox="0 0 240 54" preserveAspectRatio="none" aria-hidden="true">
      <path d="M 4 6 L 236 6 M 4 27 L 236 27 M 4 48 L 236 48" stroke="#334959" stroke-dasharray="3 3"/>
      <path :d="path" :stroke="color" fill="none" stroke-width="1.5" vector-effect="non-scaling-stroke"/>
    </svg>
    <small>{{ bounds[0].toFixed(3) }} ~ {{ bounds[1].toFixed(3) }}</small>
  </div>
  <div v-else class="muted">无样本</div>
</template>
<style scoped>.spark{display:grid;grid-template-columns:minmax(60px,1fr) auto;gap:8px;align-items:center}.spark small{color:#a7bcce;font-variant-numeric:tabular-nums}</style>
