// 环境与可选数据源：网络检测 + MetaTube。
// 两者都只是"开工前看一眼"的东西，不参与整理流程本身：
// 网络不通顶多让整理失败，MetaTube 没启动 JavSP 会自动跳过这个源。

import { api } from './api.js';
import { $ } from './dom.js';
import { state, onSync, sync } from './store.js';
import { toast, withBusy } from './ui.js';

/** 网络检测没通过时给用户看的原因 */
export function netWhy(net) {
  if (!net) return '还没有做网络检测';
  if (net.country && net.country !== 'JP') return '出口是 ' + net.country;
  return net.error || '网络不通';
}

function renderNet() {
  const badge = $('netBadge');
  const btn = $('btnNet');
  let cls = 'net';
  let text = '未检测';
  if (state.netRunning) {
    cls = 'net busy';
    text = '检测中…';
  } else if (state.net && state.net.ok) {
    cls = 'net ok';
    text = '日本 ' + (state.net.ip || '') + ' ✓';
  } else if (state.net) {
    cls = 'net bad';
    text = '检测未通过：' + netWhy(state.net);
  }
  badge.className = cls;
  badge.textContent = text;
  badge.title = text;   // 文字太长被省略号截断时，悬停能看全
  btn.disabled = state.netRunning || btn.dataset.busy === '1';
}

function renderMetatube() {
  const el = $('mtBadge');
  const bS = $('btnMtStart');
  const bT = $('btnMtStop');
  const r = state.metatube;

  if (state.mtBusy) {
    el.className = 'net busy';
    el.textContent = 'MetaTube 处理中…';
    bS.disabled = bS.dataset.busy === '1';
    bT.disabled = bT.dataset.busy === '1';
    return;
  }

  if (!r) {
    // 还没查到状态：只把"停止"关掉，"启动"留给后端自己判断
    el.className = 'net';
    el.textContent = 'MetaTube ?';
    bS.disabled = bS.dataset.busy === '1';
    bT.disabled = true;
    return;
  }

  let cls = 'net';
  let text;
  let tip;
  if (r.alive) {
    cls = 'net ok';
    text = 'MetaTube 运行中' + (r.pid ? '（PID ' + r.pid + '）' : '');
    tip = '服务地址 ' + r.server +
      (r.managed ? '；由面板启动' : '；不是面板启动的，面板只能看不能停');
  } else if (!r.exe) {
    cls = 'net bad';
    text = 'MetaTube 缺 exe';
    tip = '找不到 ' + (r.dir || 'tools\\metatube') + '\\metatube-server.exe';
  } else {
    text = 'MetaTube 未启动';
    tip = '可选源：点「启动 MetaTube」拉起（约 130MB 内存）；不启动时 JavSP 自动跳过该源';
  }
  el.className = cls;
  el.textContent = text;
  el.title = tip;

  bS.disabled = r.alive || !r.exe || bS.dataset.busy === '1';
  bT.disabled = !r.alive || !r.managed || bT.dataset.busy === '1';
  bT.title = (r.alive && !r.managed)
    ? '这个实例不是面板启动的（PID ' + (r.pid || '?') + '），请用它自己的窗口或任务管理器结束'
    : '停止面板启动的 metatube-server';
}

export function renderEnv() {
  renderNet();
  renderMetatube();
}
onSync(renderEnv);

let mtLast = 0;

/** 查一次 MetaTube 状态；平时 15 秒一次就够，别把本地服务打满 */
export async function pollMetatube(force = false) {
  if (!force && Date.now() - mtLast < 15000) return;
  mtLast = Date.now();
  const r = await api('/api/metatube');
  if (r.__down) return;
  state.metatube = r;
  renderEnv();
}

/**
 * 开始网络检测。结果由主轮询带回来（/api/status 里有 netRunning 和 net），
 * 这里不再单独开一轮轮询。
 */
export async function startNetcheck() {
  if (state.netRunning) return;
  const r = await api('/api/netcheck', {});
  if (!r.ok) { toast(r.msg, 'error'); return; }
  state.netRunning = true;
  state.net = null;
  renderEnv();
  sync();
}

async function mtStart() {
  state.mtBusy = true;
  renderEnv();
  try {
    const r = await api('/api/metatube/start', {});
    await pollMetatube(true);
    toast(r.msg, r.ok ? 'info' : 'error');
  } finally {
    state.mtBusy = false;
    renderEnv();
  }
}

async function mtStop() {
  state.mtBusy = true;
  renderEnv();
  try {
    const r = await api('/api/metatube/stop', {});
    await pollMetatube(true);
    toast(r.msg, r.ok ? 'info' : 'warn');
  } finally {
    state.mtBusy = false;
    renderEnv();
  }
}

export const actions = {
  'env.netcheck': (ds, btn) => withBusy(btn, startNetcheck),
  'env.mtStart': (ds, btn) => withBusy(btn, mtStart),
  'env.mtStop': (ds, btn) => withBusy(btn, mtStop),
};
