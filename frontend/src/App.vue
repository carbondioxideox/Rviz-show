<script setup lang="ts">
import { ref, shallowRef, onMounted, computed } from 'vue'
import { FolderOpen, Camera, X, FolderSearch, LoaderCircle } from 'lucide-vue-next'
import { api, type BagData, type Dataset, type Frame } from './model'
import Workspace from './Workspace.vue'
import BagWorkspace from './BagWorkspace.vue'
import Stages from './Stages.vue'
import LoopWorkbench from './LoopWorkbench.vue'
const dataset = shallowRef<Dataset | BagData | null>(null)
const result = computed(() => dataset.value?.format === 'rosbag2' ? null : dataset.value)
const bag = computed(() => dataset.value?.format === 'rosbag2' ? dataset.value : null)
const show = ref(false),
  busy = ref(false),
  path = ref(''),
  error = ref('')
const workspace = ref<InstanceType<typeof Workspace>>()
const stagePanel = ref(new URLSearchParams(location.search).get('view') === 'stages')
const loopPanel = ref(new URLSearchParams(location.search).get('view') === 'loop')
const overviewActive = computed(()=>!stagePanel.value&&!loopPanel.value)
const loopSelection = shallowRef<{source:number;target?:number;attempt?:number}>()
const frame = shallowRef<Frame>()
async function open(initial = false) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const url = new URL(location.href)
    const requested = initial ? url.searchParams.get('source') || '' : path.value.trim()
    const incoming = await (await api('open', { path: requested })).json()
    if (dataset.value?.id !== incoming?.id) frame.value = undefined
    if (!initial) {
      if (incoming) url.searchParams.set('source', incoming.directory)
      else url.searchParams.delete('source')
      url.searchParams.delete('kf')
      url.searchParams.delete('direction')
      url.searchParams.delete('fov')
      url.searchParams.delete('pairSource')
      url.searchParams.delete('pairTarget')
      url.searchParams.delete('pairAttempt')
      url.searchParams.delete('replayJob')
      loopSelection.value=undefined
      history.replaceState(null, '', url)
    }
    dataset.value = incoming
    show.value = !dataset.value
  } catch (e) {
    error.value = String(e)
    show.value = true
  } finally {
    busy.value = false
  }
}
async function browse() {
  error.value = ''
  busy.value = true
  try {
    const result = await (await api('choose', {})).json()
    if (result.path) path.value = result.path
  } catch (e) {
    error.value = String(e)
  } finally {
    busy.value = false
  }
}
function dialog() {
  path.value = dataset.value?.directory || new URLSearchParams(location.search).get('source') || ''
  show.value = true
  error.value = ''
  workspace.value?.pause()
}
function showStages(enabled: boolean) {
  workspace.value?.pause()
  stagePanel.value = enabled
  loopPanel.value = false
  const url = new URL(location.href)
  if (enabled) url.searchParams.set('view','stages')
  else url.searchParams.delete('view')
  history.replaceState(null,'',url)
}
function showLoop(selection?: {source:number;target?:number;attempt?:number}) {
  if(loopPanel.value&&!selection)return
  workspace.value?.pause()
  stagePanel.value=false
  loopPanel.value=true
  loopSelection.value=selection
  const url=new URL(location.href)
  url.searchParams.set('view','loop')
  if(selection)url.searchParams.delete('replayJob')
  for(const [key,value] of Object.entries({pairSource:selection?.source,pairTarget:selection?.target,pairAttempt:selection?.attempt})) {
    if(value!=null)url.searchParams.set(key,String(value))
    else if(selection)url.searchParams.delete(key)
  }
  history.replaceState(null,'',url)
}
function openFrame(id: number) { showStages(false); workspace.value?.jump(id) }
onMounted(() => open(true))
</script>

<template>
  <header>
    <img src="/mark.svg" width="31" height="31" alt="" /><b>SLAM Analyzer</b
    ><span class="version">v0.2.0</span>
    <div class="divider"></div>
    <button class="source" @click="dialog" :title="dataset?.directory">
      <FolderOpen />{{ dataset?.name || '选择数据目录' }}
    </button>
    <div class="grow"></div>
    <button class="button" v-if="result" :aria-pressed="overviewActive" @click="showStages(false)">地图与回环</button>
    <button class="button" v-if="result" :aria-pressed="stagePanel" @click="showStages(true)">阶段与配置</button>
    <button class="button" v-if="result" :aria-pressed="loopPanel" @click="showLoop()">回环实验</button>
    <button class="button" v-if="result && overviewActive" @click="workspace?.capture()"><Camera />视图截图</button>
    <button class="button primary" :disabled="busy" @click="dialog"><FolderOpen />打开数据</button>
  </header>
  <BagWorkspace v-if="bag" :key="bag.id" :data="bag" />
  <Workspace v-if="result" v-show="overviewActive" :key="result.id" :data="result" :active="overviewActive" ref="workspace" @frame="frame = $event" />
  <Stages v-if="result && stagePanel" :key="result.id" :data="result" :frame="frame" @openFrame="openFrame" @openLoop="showLoop" />
  <LoopWorkbench v-if="result && loopPanel" :key="result.id" :data="result" :selection="loopSelection" />
  <div v-if="!dataset && busy" class="center"><LoaderCircle class="spinner" />正在索引本地数据…</div>
  <div class="shade" v-if="show" @keydown.esc="dataset && (show = false)">
    <form role="dialog" aria-label="打开数据" @submit.prevent="open()">
      <div class="row">
        <h2>打开录包或算法结果</h2>
        <div class="grow"></div>
        <button v-if="dataset" type="button" @click="show = false" aria-label="关闭"><X /></button>
      </div>
      <p>选择 ROS 2 SQLite 录包、SLAM3D 结果目录，或任意建图算法导出的 TUM 轨迹。</p>
      <p class="muted">通用目录可附带点云、回环和阶段指标。缺少阶段数据时会显示未记录。</p>
      <div class="row">
        <input
          v-model="path"
          required
          :disabled="busy"
          placeholder="本地绝对路径"
          aria-label="数据目录"
          class="grow"
        /><button type="button" class="button" @click="browse" :disabled="busy">
          <FolderSearch />浏览
        </button>
      </div>
      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <div class="row foot">
        <span class="muted">只读载入 · 数据保留在本机</span>
        <div class="grow"></div>
        <button class="button primary" :disabled="busy || !path.trim()">
          {{ busy ? '读取中…' : '载入数据' }}
        </button>
      </div>
    </form>
  </div>
</template>
