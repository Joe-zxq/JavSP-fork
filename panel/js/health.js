// 库健康：只读扫描 + 一键修复 + 补刮削。
//
// 扫描是只读的；修复和补刮削都会写文件，所以这两个入口一律先弹确认，
// 把影响范围（目录、做什么、会不会删东西、备份）写清楚再动手。

import { api } from './api.js';
import { $, escapeHtml } from './dom.js';
import { state, sync } from './store.js';
import { toast, withBusy } from './ui.js';
import { markStarting } from './tools.js';

// 与后端 panel.py 的 FIX_ACTIONS / FIX_ORDER 保持一致，这里只用于显示
const FIX_NAMES = {
  stale: '空壳目录',
  foreign: '外来元数据',
  genre: 'genre 格式',
  censor: '打码标记',
};
const FIX_KEYS = ['stale', 'foreign', 'genre', 'censor'];

// 每个数据问题：显示名、后端 key、说明（悬停提示和下方小字都用它）
const ISSUES = [
  ['genre 格式', 'genre',
   'genre 里有没有被塞进整串逗号（早期 bug 会把「アナル,デジモ,女子校生」当成一个分类）'],
  ['打码标记', 'censor',
   'nfo 的「无码/有码」有没有写反（-U 目录却写了有码）；只修明确写反的，不动「打码情况未知」'],
  ['空壳目录', 'stale',
   '有封面/剧照但没有视频的残留目录，通常是整理失败留下的'],
  ['外来元数据', 'foreign',
   'nfo 里有没有 IMDb/TMDB 的残留字段（Jellyfin 误匹配好莱坞片时写进去的）'],
];

const root = () => ($('healthRoot').value || '').trim();

function row(k, v, bad) {
  return `<div class="hrow"><span class="k">${escapeHtml(k)}</span>` +
         `<span class="v ${bad ? 'bad' : 'ok'}">${escapeHtml(v)}</span></div>`;
}

export function render() {
  const data = state.health;
  const body = $('healthBody');
  if (!data || data.error) {
    body.hidden = true;
    $('healthAt').textContent = (data && data.error) || '扫描失败';
    return;
  }
  body.hidden = false;
  $('healthAt').textContent = '扫描于 ' + new Date().toLocaleTimeString();

  const c = data.checks || {};
  const bf = c.backfill || {};
  const movies = bf.movies || 0;
  const fields = bf.fields || {};
  const todo = bf.count || 0;

  const score = data.score;
  $('hScore').textContent = score == null ? '—' : score;
  $('hScore').style.color = score == null ? '#8b93a5'
    : score >= 80 ? '#3ddc84'
    : score >= 60 ? '#f0d38a' : '#ff8f9c';
  $('hHint').textContent = data.score_hint || '';

  let html = '<div class="hsub">规模</div>';
  html += row('影片目录', movies + ' 部', false);
  html += row('待补刮', todo + ' 部', todo > 0);

  html += '<div class="hsub">元数据完整度</div>';
  for (const name of ['评分', '简介', '演员', '时长', '厂牌']) {
    const miss = fields[name];
    if (miss === undefined) continue;
    const have = Math.max(0, movies - miss);
    const pct = movies ? Math.round(have / movies * 100) : 0;
    const val = `${have}/${movies}（${pct}%）` + (miss ? `  · 缺 ${miss}` : '');
    html += row(name, val, miss > 0);
  }

  html += '<div class="hsub">数据问题</div>';
  for (const [label, key, tip] of ISSUES) {
    const item = c[key];
    if (!item) continue;
    const bad = item.count > 0;
    const val = bad ? `${item.count} 个待处理` : '正常';
    html += `<div class="hrow" title="${escapeHtml(tip)}">` +
            `<span class="k">${escapeHtml(label)}</span>` +
            `<span class="v ${bad ? 'bad' : 'ok'}">${escapeHtml(val)}</span>` +
            (bad
              ? `<button class="mini" data-action="health.fixOne" data-key="${escapeHtml(key)}">修复</button>`
              : '') +
            '</div>';
    html += `<div class="hnak">${escapeHtml(tip)}</div>`;
  }
  $('hRows').innerHTML = html;
}

/** 只读扫描：后端去跑 tools 下各脚本的 report 模式 */
export async function scan() {
  if (state.healthBusy) return;
  const dir = root();
  if (!dir) {
    $('healthAt').textContent = '请先填库目录';
    return;
  }
  state.healthBusy = true;
  const btn = $('btnHealth');
  btn.textContent = '扫描中…';
  $('healthAt').textContent = '正在扫描（约 5-10 秒）';
  sync();
  try {
    const r = await api('/api/health?root=' + encodeURIComponent(dir));
    state.health = r.__down ? { error: r.msg } : r;
    render();
  } finally {
    state.healthBusy = false;
    btn.textContent = '重新扫描';
    sync();   // 按钮可用性由 main.js 统一重算
  }
}

function fixTargets() {
  const c = (state.health && state.health.checks) || {};
  return FIX_KEYS.filter((k) => c[k] && c[k].count > 0);
}

async function runFix(targets, label) {
  const dir = root();
  if (!dir) { toast('请先填库目录', 'warn'); return; }
  if (!confirm(`将修改 ${dir} 下的文件：\n\n${label}\n\n` +
               '· 每个 nfo 改前自动备份为 .bak\n· 空壳目录会被删除\n\n继续吗？')) {
    return;
  }
  const r = await api('/api/fix', { targets, root: dir });
  if (!r.ok) { toast(r.msg, 'error'); return; }
  $('toolLog').hidden = false;
  markStarting();
  $('fixText').textContent = `已启动：${label}，完成后自动重新扫描`;
  // 先按"已启动"处理，下一轮轮询会校正
  state.toolRunning = true;
  state.toolName = 'fix';
  sync();
}

async function fixAll() {
  const targets = fixTargets();
  if (!targets.length) { toast('没有需要修复的项目', 'info'); return; }
  await runFix(targets, targets.map((t) => FIX_NAMES[t]).join('、'));
}

async function fixOne(key) {
  await runFix([key], FIX_NAMES[key] || key);
}

async function startBackfill() {
  const dir = root();
  if (!dir) { toast('请先填库目录', 'warn'); return; }
  const todo = (state.health && state.health.checks &&
                state.health.checks.backfill && state.health.checks.backfill.count) || 0;
  if (!todo) { toast('没有需要补刮的影片', 'info'); return; }
  const mins = Math.max(1, Math.round(todo * 1.8 / 60));
  if (!confirm(`将联网抓取 ${todo} 部影片的缺失信息，预计约 ${mins} 分钟。\n\n` +
               '· 只补空字段，已有值不动\n· 每个 nfo 改前自动备份为 .bak\n' +
               '· 可随时点「停止补刮削」\n\n继续吗？')) {
    return;
  }
  const r = await api('/api/backfill', { root: dir, limit: 0 });
  if (!r.ok) { toast(r.msg, 'error'); return; }
  $('toolLog').hidden = false;
  markStarting();
  $('bfProgress').hidden = false;
  $('bfText').textContent = '启动中…';
  state.toolRunning = true;
  state.toolName = 'backfill';
  sync();
}

/** 补刮削进度条：只有它是长任务，需要"第几个/共几个" */
export function applyBackfill(r) {
  if (r.name !== 'backfill' || !r.running) return;
  const p = r.progress || {};
  $('bfProgress').hidden = false;
  $('bfText').textContent = '补刮削中…';
  if (!p.total) return;
  const pct = Math.round(p.done / p.total * 100);
  $('bfFill').style.width = pct + '%';
  $('bfDetail').textContent =
    `${p.done}/${p.total}（${pct}%）· 补齐 ${p.ok} · 没补到 ${p.skip} · 失败 ${p.fail}`;
}

/**
 * 修复/补刮削从"在跑"变成"已结束"时由 main.js 调用：
 * 把结果写出来，再重新扫一次库，让上面的数字立刻更新。
 */
export async function onFinished(r) {
  if (r.name === 'backfill') {
    const p = r.progress || {};
    $('bfText').textContent = `完成：补齐 ${p.ok || 0}，没补到 ${p.skip || 0}，失败 ${p.fail || 0}`;
  } else if (r.name === 'fix') {
    $('fixText').textContent = '修复完成，正在重新扫描…';
  }
  await scan();
  if (r.name === 'fix') {
    $('fixText').textContent = r.code === 0
      ? '修复完成'
      : `修复结束（退出码 ${r.code}，见工具输出）`;
  }
}

export const actions = {
  'health.scan': (ds, btn) => withBusy(btn, scan),
  'health.fixAll': (ds, btn) => withBusy(btn, fixAll),
  'health.fixOne': (ds, btn) => withBusy(btn, () => fixOne(ds.key)),
  'health.backfill': (ds, btn) => withBusy(btn, startBackfill),
};
