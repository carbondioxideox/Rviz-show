<script setup lang="ts">
import { ref, shallowRef, onMounted } from 'vue'
import { FolderOpen, Camera, X, FolderSearch, LoaderCircle } from 'lucide-vue-next'
import { api, type Dataset } from './model'
import Workspace from './Workspace.vue'
const dataset = shallowRef<Dataset | null>(null)
const show = ref(false),
  busy = ref(false),
  path = ref(''),
  error = ref('')
const workspace = ref<InstanceType<typeof Workspace>>()
async function open(initial = false) {
  busy.value = true
  error.value = ''
  try {
    dataset.value = await (await api('open', { path: initial ? '' : path.value.trim() })).json()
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
  path.value = dataset.value?.directory || ''
  show.value = true
  error.value = ''
  workspace.value?.pause()
}
onMounted(() => open(true))
</script>

<template>
  <header>
    <img src="/mark.svg" width="31" height="31" alt="" /><b>SLAM Analyzer</b
    ><span class="version">v0.1.2</span>
    <div class="divider"></div>
    <button class="source" @click="dialog" :title="dataset?.directory">
      <FolderOpen />{{ dataset?.name || '选择数据目录' }}
    </button>
    <div class="grow"></div>
    <span v-if="dataset" class="connected"><i class="dot"></i>本地数据</span>
    <button class="button" v-if="dataset" @click="workspace?.capture()"><Camera />视图截图</button>
    <button class="button primary" @click="dialog"><FolderOpen />打开目录</button>
  </header>
  <Workspace v-if="dataset" :key="dataset.id" :data="dataset" ref="workspace" />
  <div v-else-if="busy" class="center"><LoaderCircle class="spinner" />正在读取建图结果…</div>
  <div class="shade" v-if="show" @keydown.esc="dataset && (show = false)">
    <form role="dialog" aria-label="打开建图结果" @submit.prevent="open()">
      <div class="row">
        <h2>打开建图结果</h2>
        <div class="grow"></div>
        <button v-if="dataset" type="button" @click="show = false" aria-label="关闭"><X /></button>
      </div>
      <p>选择 SLAM3D 建图目录，或含 trajectory.tum 的通用数据目录。也可粘贴 TUM 轨迹文件的绝对路径。</p>
      <p class="muted">
        通用轨迹每行填写秒时间戳、XYZ 和四元数 xyzw。目录可搭配 global.pcd、clouds/ 和
        loops.jsonl。只有轨迹时不会推断回环。
      </p>
      <div class="row">
        <input
          v-model="path"
          required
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
