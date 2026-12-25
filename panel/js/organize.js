// 整理新片：开始 / 停止 / 强制结束 / 实时日志 / 进度。
// 状态统一放在 store.js，这里只负责"把服务端返回的东西画出来"。

import { api } from './api.js';
import { $, appendLog, clearLogBox } from './dom.js';
import { refresh, state, sync } from './store.js';
import { toast, withBusy } from './ui.js';
import { netWhy } from './env.js';

const DEFAULT_PATTERN = '{actress}/[{num}] {title}';

// 日志是增量读的：offset = 已经取到服务端日志的哪个位置。
// lastTotal = 最近一次知道的服务端日志总长度（清空日志时要从这里接着取）。
let offset = 0;
let lastTotal = 0;

export const logOffset = () => offset;

export function readForm() {
  return {
    scan: $('scan').value.trim(),
    output: $('output').value.trim(),
    pattern: $('pattern').value.trim() || DEFAULT_PATTERN,
    workers: parseInt($('workers').value, 10) || 1,
  };
}

/** 把 /api/status 返回的日志增量画进日志框 */
export function applyLog(r) {
  const pre = $('log');
  if (r.total < offset) {
    // 服务端超过 4000 段会丢掉最旧的日志，总长度变小，本地 offset 就失效了。
    // 这时清空重取，避免把同一段文本重复刷进框里。
    clearLogBox(pre);
    offset = 0;
  }
  appendLog(pre, r.log);
  offset = r.total;
  lastTotal = r.total;
}

/**
 * 清空日志框：只清屏幕。
 * offset 必须跳到服务端当前末尾 —— 置 0 的话，下一轮轮询会把已经清掉的
 * 日志全部再刷回来（这是旧版本的一个 bug）。
 */
export function clearLog() {
  clearLogBox($('log'));
  offset = lastTotal;
}

export function renderProgress() {
  const p = state.progress;
  const fill = $('pfill');
  const text = $('pText');
  if (!p || !p.total) {
    fill.style.width = '0%';
    text.textContent = '—';
    return;
  }
  const pct = Math.max(0, Math.min(100, Math.round(p.processed / p.total * 100)));
  fill.style.width = pct + '%';
  const mins = Math.round((state.elapsed || 0) / 60);
  let s;
  if (p.processed >= p.total) {
    s = `${p.processed}/${p.total}（100%）· 用时 ${mins} 分`;
  } else {
    s = `${p.processed}/${p.total}（${pct}%）· 已用 ${mins} 分`;
    s += (state.eta === null || state.eta === undefined)
      ? ' · 剩余时间计算中'
      : ` · 预计还剩 ${Math.max(1, Math.round(state.eta / 60))} 分`;
  }
  if (p.failed) s += ` · 失败 ${p.failed}`;
  text.textContent = s;
}

/** 顶部状态条里那行紧凑进度（只给正在跑的整理任务用） */
export function compactProgress() {
  const p = state.progress;
  if (!state.running || !p || !p.total) return '';
  const pct = Math.max(0, Math.min(100, Math.round(p.processed / p.total * 100)));
  return `${p.processed}/${p.total}（${pct}%）`;
}

async function start() {
  const form = readForm();
  if (!form.scan || !form.output) {
    toast('请先填写扫描目录和输出根目录', 'warn');
    return;
  }
  if (!state.net || !state.net.ok) {
    const tip = state.net
      ? `网络检测未通过（${netWhy(state.net)}）。`
      : '还没有做网络检测。';
    if (!confirm(`${tip}\n\n现在开始整理大概率全部失败，仍然继续？`)) return;
  }
  const r = await api('/api/start', form);
  if (!r.ok) { toast(r.msg, 'error'); return; }

  // 服务端已重置日志，本地也跟着清空，从头开始收
  clearLogBox($('log'));
  offset = 0;
  lastTotal = 0;
  // 先按"已启动"处理，按钮立刻变灰；下一轮轮询会用服务端的真实状态校正
  state.running = true;
  state.stopping = false;
  state.progress = null;
  sync();
}

async function stop() {
  const r = await api('/api/stop', {});
  if (!r.ok) { toast(r.msg, 'warn'); return; }
  state.stopping = true;
  sync();
  refresh();
}

async function forceStop() {
  if (!confirm('强制结束会立刻杀掉整理进程，正在复制/写入的文件可能残缺。\n\n确定要强制结束吗？')) {
    return;
  }
  const r = await api('/api/force-stop', {});
  toast(r.msg, r.ok ? 'warn' : 'error');
  refresh();
}

export const actions = {
  'organize.start': (ds, btn) => withBusy(btn, start),
  'organize.stop': () => stop(),
  'organize.forceStop': (ds, btn) => withBusy(btn, forceStop),
  'organize.clearLog': () => clearLog(),
};
