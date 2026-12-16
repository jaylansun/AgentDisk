<script setup lang="ts">
import { CircleCheck, History, Inbox } from '@lucide/vue'
import { change, size, total, when, type Activity, type Receipt } from './model'
import { usePage } from './library'
import Pager from './Pager.vue'

const { data, offset, busy, load } = usePage<Activity>('history', () => ({}))
const states = { moved: '已移入', skipped: '跳过', failed: '失败', pending: '待核对' }
const titles = {
  cleanup: '空间清理', files: '缓存与日志', task: '旧任务清理', uninstall: '应用卸载',
  codexUninstall: 'Codex 应用卸载', codexRetry: 'Codex 卸载残留清理',
}
const moved = (items: Receipt[]) => items.reduce((n, x) => n + (x.status === 'moved' ? x.amount : 0), 0)
</script>

<template>
  <section class="log">
    <h2>操作记录 <span class="secondary">近 30 天 · 仅保存在本机</span></h2>
    <div v-for="item in data.rows" :key="item.when" class="file-row">
      <template v-if="item.type === 'scan'">
        <CircleCheck :size="18"/>
        <span>{{ item.complete ? '扫描完成' : '扫描完成，部分未读' }}
          <small>{{ item.files.toLocaleString() }} 个文件 · {{ size(total(item.sizes)) }} ·
            跳过 {{ total(item.skips) }} 项 · {{ item.seconds }} 秒</small>
        </span>
      </template>
      <template v-else>
        <History :size="18"/>
        <span>{{ titles[item.kind] }} · 移入废纸篓 {{ size(moved(item.items)) }}
          <small class="outcomes">
            <span v-for="(label, key) in states" :key="key">
              {{ label }} {{ item.items.filter(x => x.status === key).length }}
            </span>
          </small>
          <small v-if="item.kind === 'codexUninstall' && item.items[0]?.status === 'moved'
            && item.items.some(r => r.status === 'failed' || r.status === 'skipped')">
            可在「应用卸载」复查 Codex 卸载残留。
          </small>
          <small>卷可用 {{ size(item.before) }} → {{ size(item.after) }}
            <template v-if="item.after != null && item.before != null">（{{ change(item.after - item.before) }}）</template>
            · 可能有同期写入
          </small>
          <details>
            <summary>查看逐项结果</summary>
            <div v-for="row in item.items" :key="row.original" class="receipt selectable">
              {{ states[row.status] }} · {{ size(row.amount) }} · {{ row.reason }}
              <small>{{ row.original }}</small><small v-if="row.destination">→ {{ row.destination }}</small>
            </div>
          </details>
        </span>
      </template>
      <time>{{ when(item.when, true) }}</time>
    </div>
    <div v-if="!busy && !data.rows.length" class="empty"><Inbox/>暂无操作记录</div>
    <Pager :offset="offset" :length="data.rows.length" :more="data.more" :step="30" @load="load"/>
  </section>
</template>
