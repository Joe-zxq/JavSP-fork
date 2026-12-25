// 验证工具（verify.py 的 quick / e2e / audit）。
//
// 库修复和补刮削在后端跟它们共用同一个"工具槽位"，所以这里管的是槽位本身：
// 日志、运行状态、停止。补刮削的进度条在 health.js 里画。

import { api } from './api.js';
import { $, appendLog, clearLogBox } from './dom.js';
import { refresh, state, sync } from './store.js';
import { toast, withBusy } from './ui.js';

const TITLES = {
  quick: '快速自检',
  e2e: '端到端测试',
  audit: '审计输出目录',
  fix: '库修复',
  backfill: '补刮削',
};

export const toolTitle = (name) => TITLES[name] || name || '工具';

let offset = 0;
let tail = 0;       // 结束后再多轮询两轮，避免漏掉最后几行输出
let active = false; // 有工具在跑/刚跑完时才轮询，空闲不打扰

export const toolOffset = () => offset;
export const isActive = () => active;

/** 页面刷新后接上正在跑的工具 */
export function wake() {
  active = true;
  tail = 0;
}

/** 工具刚启动、还没拿到第一份状态时先把文案换掉，别留着上一轮的结果 */
export function markStarting() {
  $('toolText').textContent = '启动中…';
}

function resetLog() {
  const pre = $('toolLog');
  clearLogBox(pre);
  pre.hidden = false;
  offset = 0;
  tail = 0;
  active = true;
  markStarting();
}

async function start(name) {
  if (state.running) { toast('整理任务正在运行，等它结束再跑工具', 'warn'); return; }
  if (state.toolRunning) { toast('已有工具在运行', 'warn'); return; }
  const r = await api('/api/tool/start', { name, root: $('output').value.trim() });
  if (!r.ok) { toast(r.msg, 'error'); return; }
  resetLog();
  // 先按"已启动"处理，下一轮轮询会校正
  state.toolRunning = true;
  state.toolName = name;
  state.toolCode = null;
  sync();
}

async function stop() {
  const r = await api('/api/tool/stop', {});
  if (!r.ok) toast(r.msg, 'warn');
  refresh();
}

/** 把 /api/tool/status 的响应画出来，并决定还要不要继续轮询 */
export function applyStatus(r) {
  const pre = $('toolLog');
  if (r.total < offset) {   // 服务端裁剪过旧日志，本地 offset 失效
    clearLogBox(pre);
    offset = 0;
  }
  if (r.log) {
    appendLog(pre, r.log);
    pre.hidden = false;
  }
  offset = r.total;

  state.toolRunning = r.running;
  state.toolName = r.name;
  state.toolCode = r.code;
  state.toolProgress = r.progress || null;

  if (r.running) {
    tail = 0;
    $('toolText').textContent = `运行中…（${toolTitle(r.name)}）`;
  } else {
    tail += 1;
    $('toolText').textContent = r.code === 0
      ? '完成（通过）'
      : (r.code === null || r.code === undefined)
        ? '空闲'
        : `完成（退出码 ${r.code}，见下方输出）`;
  }
  // 子进程刚退出时，读取线程可能还有最后一块没落盘，多等两轮再停
  active = r.running || tail < 2;
}

export const actions = {
  // HTML 里写 data-action="tools.start" data-name="quick"
  'tools.start': (ds, btn) => withBusy(btn, () => start(ds.name)),
  'tools.stop': () => stop(),
};
