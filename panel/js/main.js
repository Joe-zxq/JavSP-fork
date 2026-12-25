// 入口：把各功能区注册的动作接到事件委托上，统一轮询后端状态，
// 再按状态重算所有按钮的可用性。
//
// 约定：功能区不直接改别的区域的按钮，只改 store.js 里的状态再调 sync()，
// 由这里统一重画 —— 这样"按钮为什么灰"只有一处逻辑。

import { api } from './api.js';
import { $ } from './dom.js';
import { state, onRefresh, onSync, sync } from './store.js';
import { toast } from './ui.js';
import * as browse from './browse.js';
import * as env from './env.js';
import * as organize from './organize.js';
import * as health from './health.js';
import * as tools from './tools.js';
import * as reports from './reports.js';

const actions = {
  ...browse.actions,
  ...env.actions,
  ...organize.actions,
  ...health.actions,
  ...tools.actions,
  ...reports.actions,
};

/**
 * 事件委托：页面上所有按钮都写 data-action，这里统一分发。
 * HTML 里不用内联 onclick，模块之间也不用互相暴露全局函数。
 */
function dispatch(e) {
  const el = e.target.closest('[data-action]');
  if (!el || el.disabled) return;
  const fn = actions[el.dataset.action];
  if (!fn) {
    console.warn('[panel] 未注册的动作:', el.dataset.action);
    return;
  }
  fn(el.dataset, el);
}
document.addEventListener('click', dispatch);
document.addEventListener('change', dispatch);   // 下拉框用

function setDisabled(el, off) {
  if (el) el.disabled = off || el.dataset.busy === '1';
}

/** 按当前状态重算所有按钮；任何状态变化后都会走一遍 */
function syncButtons() {
  const { running, toolRunning, toolName } = state;
  const busy = running || toolRunning;

  setDisabled($('btnStart'), busy);
  setDisabled($('btnStop'), !running || state.stopping);
  setDisabled($('btnForce'), !running);
  setDisabled($('btnHealth'), state.healthBusy);
  setDisabled($('btnQuick'), busy);
  setDisabled($('btnE2e'), busy);
  setDisabled($('btnAudit'), busy);
  setDisabled($('btnToolStop'), !toolRunning);
  setDisabled($('btnFixAll'), busy);
  setDisabled($('btnBackfill'), busy);
  setDisabled($('btnBfStop'), !(toolRunning && toolName === 'backfill'));

  // 顶部状态条：哪个长任务在跑，就给哪个停止入口
  $('tbStop').hidden = !running;
  $('tbToolStop').hidden = !toolRunning;
  $('tbToolStop').textContent = toolName === 'backfill' ? '停止补刮削'
    : toolName === 'fix' ? '停止修复'
    : '停止工具';
  setDisabled($('tbStop'), state.stopping);
  setDisabled($('tbToolStop'), false);
}
onSync(syncButtons);

/** 整理任务的状态文案（顶部状态条用） */
function jobText(r) {
  if (r.running && r.stopping) {
    const exits = r.exits || [];
    const done = exits.filter((x) => x !== null && x !== undefined).length;
    return `正在停止…（${done}/${exits.length || 1} 个进程已退出，其余跑完当前影片后退出）`;
  }
  if (r.running) {
    return '运行中…' + (r.workers > 1 ? `（${r.workers} 进程）` : '');
  }
  if (r.stopping) {
    return r.exit === 0
      ? '已停止（各进程都跑完了当前影片，可再次开始继续）'
      : '已停止（有进程异常退出，请看日志）';
  }
  if (r.exit === null || r.exit === undefined) {
    return r.cmd && r.cmd.length ? '就绪' : '空闲';
  }
  return r.exit === 0 ? '已完成' : '已结束（有进程异常退出，看日志）';
}

function renderTop(r) {
  // 有工具在跑时把工具名带出来；只有工具在跑就别再显示"空闲"，直接说工具
  const job = jobText(r);
  const tool = `${tools.toolTitle(state.toolName)}运行中…`;
  $('statusText').textContent = state.toolRunning
    ? (state.running ? `${job} · ${tool}` : tool)
    : job;
  $('dot').className = 'dot' + (state.running ? ' run' : '');
  $('tbText').textContent = organize.compactProgress();
}

function onDown() {
  if (state.connected) {
    state.connected = false;
    toast('面板连接已断开：黑窗口被关了？恢复后会自动重连', 'error');
  }
  $('statusText').textContent = '面板连接已断开，正在重试…';
  $('dot').className = 'dot off';
  $('tbText').textContent = '';
  sync();
}

let ticking = false;
let wasRunning = false;
let toolWasRunning = false;
let timer = null;
let rerun = false;   // 上一轮还没回来时又有动作改了状态：结束后补一轮

async function tick() {
  if (ticking) {   // 上一轮还没回来：不叠请求，记下来等它结束再补一轮
    rerun = true;
    return;
  }
  ticking = true;
  try {
    const r = await api('/api/status?offset=' + organize.logOffset());
    if (r.__down) { onDown(); return; }
    state.connected = true;

    organize.applyLog(r);
    state.running = r.running;
    state.stopping = r.stopping;
    state.exit = r.exit;
    state.workers = r.workers;
    state.progress = r.progress;
    state.elapsed = r.elapsed;
    state.eta = r.eta;
    state.netRunning = r.netRunning;
    state.net = r.net;
    if (r.toolRunning) {
      tools.wake();
      toolWasRunning = true;
    }

    // 工具槽位：只有它在跑/刚跑完时才去取
    if (tools.isActive()) {
      const t = await api('/api/tool/status?offset=' + tools.toolOffset());
      if (!t.__down) {
        tools.applyStatus(t);
        health.applyBackfill(t);
        if (toolWasRunning && !t.running && t.code !== null && t.code !== undefined) {
          // 修复/补刮削改过文件：重新扫一次库，数字立刻更新
          if (t.name === 'fix' || t.name === 'backfill') await health.onFinished(t);
        }
        toolWasRunning = t.running;
      }
    }

    await env.pollMetatube();

    renderTop(r);
    organize.renderProgress();
    env.renderEnv();
    sync();

    if (wasRunning && !r.running) reports.load();   // 刚跑完，刷新历史
    wasRunning = r.running;
  } catch (err) {
    console.error('[panel] 轮询出错', err);
  } finally {
    ticking = false;
    if (rerun) {
      rerun = false;
      setTimeout(run, 0);
    }
  }
}

/** 轮询间隔：有任务在跑要跟得上，空闲和后台标签页就降频，别把本机服务打满 */
function interval() {
  if (!state.connected) return 3000;
  if (document.hidden) return 3000;
  if (state.running || state.toolRunning || state.netRunning) return 700;
  return 2500;
}

function schedule() {
  clearTimeout(timer);
  timer = setTimeout(run, interval());
}

/** 一轮：取一次状态，再按新状态排下一轮。整个轮询只有这一条链，
 *  每次 schedule() 都会清掉上一个定时器，所以不会出现两条链同时跑。 */
async function run() {
  await tick();
  schedule();
}

// 功能区调 refresh() 时走这里：立刻取一次，再按新状态重排下一轮
onRefresh(() => {
  clearTimeout(timer);
  timer = setTimeout(run, 30);
});

// 标签页切回前台时立刻取一次，别让用户盯着旧状态
document.addEventListener('visibilitychange', () => {
  if (document.hidden) return;
  clearTimeout(timer);
  timer = setTimeout(run, 0);
});

async function init() {
  const cfg = await api('/api/config');
  if (!cfg.__down) {
    if (cfg.scan) $('scan').value = cfg.scan;
    if (cfg.output) $('output').value = cfg.output;
    $('pattern').value = cfg.pattern || '{actress}/[{num}] {title}';
    $('workers').value = String(cfg.workers || 3);
    if (cfg.log_file) $('logFile').textContent = cfg.log_file;
    // 库健康默认检查输出根目录（已整理好的库）
    if (cfg.output) $('healthRoot').value = cfg.output;
  }
  sync();
  await run();
  reports.load();
  // 打开页面先自动查一次网络，省得忘记
  if (!cfg.__down && cfg.verify_py) env.startNetcheck();
}

init();
