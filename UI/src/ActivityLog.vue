<script setup lang="ts">
import { CircleCheck, History, Inbox } from '@lucide/vue'
import { change, size, total, when, type Activity } from './model'
import { usePage } from './library'
import Pager from './Pager.vue'
import ReceiptList from './ReceiptList.vue'

const { data, offset, busy, load } = usePage<Activity>('history', () => ({}))
const states = { moved: '已移入', skipped: '跳过', failed: '失败', pending: '待核对' }
const titles = {
  project: '项目休眠', manifest: '已登记的临时文件清理',
  disk: '整盘文件清理',
  frames: '连续图片清理', generated: '生成图片清理',
  session: '删除本地会话记录', duplicates: '重复媒体清理', safe: '一键安全清理', cleanup: '空间清理', files: '缓存与日志', task: '旧任务清理', uninstall: '应用卸载',
  codexUninstall: 'Codex 应用卸载', codexRetry: 'Codex 卸载残留清理',
}
</script>

<template>
  <section class="log">
    <h2>操作记录 <span class="secondary">近 30 天 · 仅保存在本机</span></h2>
    <div v-for="item in data.rows" :key="item.type === 'move' ? 'op' + item.op : item.when" class="file-row">
      <template v-if="item.type === 'scan'">
        <CircleCheck :size="18"/>
        <span>{{ item.complete ? '扫描完成' : '扫描完成，部分未读' }}
          <small>{{ item.files.toLocaleString() }} 个文件 · {{ size(total(item.sizes)) }} ·
            跳过 {{ total(item.skips) }} 项 · {{ item.seconds }} 秒</small>
        </span>
      </template>
      <template v-else>
        <History :size="18"/>
        <span>{{ titles[item.kind] }} · 移入废纸篓 {{ size(item.outcome.amount) }}
          <small class="outcomes">
            <span v-for="(label, key) in states" :key="key">
              {{ label }} {{ item.outcome[key] }}
            </span>
          </small>
          <small v-if="item.kind === 'codexUninstall' && item.items[0]?.status === 'moved'
            && item.items.some(r => r.status === 'failed' || r.status === 'skipped')">
            可在「应用管理」复查 Codex 卸载残留。
          </small>
          <small>卷可用 {{ size(item.before) }} → {{ size(item.after) }}
            <template v-if="item.after != null && item.before != null">（{{ change(item.after - item.before) }}）</template>
            · 可能有同期写入
          </small>
          <details>
            <summary>查看逐项结果</summary>
            <ReceiptList :op="item.op" :items="item.items" :more="item.more" :states="states"/>
          </details>
        </span>
      </template>
      <time>{{ when(item.when, true) }}</time>
    </div>
    <div v-if="!busy && !data.rows.length" class="empty"><Inbox/>暂无操作记录</div>
    <Pager :offset="offset" :length="data.rows.length" :more="data.more" :step="30" @load="load"/>
  </section>
</template>
