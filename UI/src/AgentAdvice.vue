<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { ChevronDown, RefreshCw } from '@lucide/vue'
import { analysis, analyze, analyzing, call, moving, scanning, stopAnalysis } from './library'
import { sources } from './model'

type Provider = 'codex' | 'claude'
type Connection = { id: Provider, adapter: boolean, cli: boolean, npm: boolean, package: string }
type Settings = { mode: string, providers: Connection[], once: boolean }
type Job = 'agentConfigure' | 'agentInstall' | 'agentCheck'
const settings = shallowRef<Settings>()
const job = ref<Job>()
const state = ref('')
const disabled = computed(() => !!job.value || scanning.value || analyzing.value || moving.value)
async function refresh() {
  state.value = ''
  settings.value = await call<Settings>('agentStatus')
}
async function configure(event: Event) {
  const select = event.target as HTMLSelectElement
  const mode = select.value
  select.value = settings.value?.mode ?? 'ask'
  if (disabled.value || mode === settings.value?.mode) return
  job.value = 'agentConfigure'
  state.value = ''
  const result = await call<Settings>('agentConfigure', { mode })
  if (result) {
    settings.value = result
    analysis.value = { status: 'local' }
    if (mode !== 'local') void analyze()
  }
  job.value = undefined
}
async function adapter(provider: Provider, action: 'agentInstall' | 'agentCheck') {
  if (disabled.value) return
  job.value = action
  state.value = ''
  if (action === 'agentInstall') {
    const result = await call<Settings>(action, { provider })
    if (result) {
      settings.value = result
      state.value = '已安装，可在上方选择 ACP。'
    }
  } else {
    const result = await call<{ text: string }>(action, { provider })
    if (result) state.value = result.text
  }
  job.value = undefined
}
function cancel() {
  if (job.value) void call('agentCancel')
}
onMounted(refresh)
watch(analyzing, active => { if (!active) void refresh() })
onBeforeUnmount(cancel)
</script>

<template>
  <section v-if="settings" class="menu-options agent-settings">
    <label class="toggle-row">清理计划分析
      <span class="select-glass">
        <select aria-label="清理计划分析" :value="settings.mode" :disabled="disabled" @change="configure">
          <option v-if="settings.mode === 'ask'" value="ask" disabled>{{ settings.once ? '仅本次授权' : '首次使用时询问' }}</option>
          <option value="local">仅本机规则</option>
          <option v-for="p in settings.providers" :key="p.id" :value="p.id" :disabled="!p.cli">
            {{ sources[p.id].label }} · CLI{{ p.cli ? '' : '（未找到）' }}
          </option>
          <template v-for="p in settings.providers" :key="p.id + '-acp'">
            <option v-if="p.adapter || settings.mode === p.id + '-acp'" :value="p.id + '-acp'" :disabled="!p.adapter">
              {{ sources[p.id].label }} · ACP{{ p.adapter ? '' : '（未找到）' }}
            </option>
          </template>
        </select>
        <ChevronDown :size="13"/>
      </span>
    </label>
    <p class="secondary">CLI 使用本机登录，不续接会话。应用仅提供分类统计，CLI 可能附加运行环境信息、联网并消耗额度。</p>
    <button v-if="analyzing" class="link-button" @click="stopAnalysis">停止本次分析</button>
    <details>
      <summary>高级选项 · ACP 适配器</summary>
      <p class="secondary">CLI 无需安装适配器。ACP 可能额外占用数百 MB，并由适配器保留记录。</p>
      <div v-for="p in settings.providers" :key="p.id" class="toggle-row">
        <span>{{ sources[p.id].label }}</span>
        <button v-if="p.adapter" :disabled="disabled" class="link-button" @click="adapter(p.id, 'agentCheck')">测试连接</button>
        <button v-else-if="p.npm" :disabled="disabled" class="link-button" :title="p.package" @click="adapter(p.id, 'agentInstall')">安装适配器…</button>
        <span v-else class="secondary">未找到 npm</span>
      </div>
      <button class="link-button" :disabled="disabled" @click="refresh"><RefreshCw :size="13"/>重新检测</button>
      <button v-if="job" class="link-button" @click="cancel">停止</button>
      <p v-if="state" class="secondary" role="status">{{ state }}</p>
    </details>
  </section>
</template>
