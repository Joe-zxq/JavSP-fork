// 最近运行：后端每次整理结束会落一份 JSON 报告（panel/reports/），这里只负责读出来展示。

import { api } from './api.js';
import { $ } from './dom.js';

let reports = [];

export async function load() {
  const r = await api('/api/reports');
  if (r.__down) return;
  reports = r.reports || [];
  const sel = $('reportSel');
  sel.textContent = '';
  if (!reports.length) {
    sel.add(new Option('暂无记录', ''));
  } else {
    reports.forEach((x, i) => {
      // 用 Option 而不是拼 innerHTML：id 和数字都来自文件内容，
      // 不该有机会被当成标签解析
      sel.add(new Option(`${x.id.replace('run-', '')} · ${x.ok}/${x.total}`, String(i)));
    });
  }
  show();
}

export function show() {
  const idx = parseInt($('reportSel').value || '0', 10);
  const d = reports[idx];
  const pre = $('reportLog');
  const meta = $('reportMeta');
  if (!d) {
    $('reportText').textContent = '—';
    meta.textContent = '';
    pre.hidden = true;
    return;
  }

  $('reportText').textContent =
    `成功 ${d.ok}/${d.total}，失败 ${d.failed}，用时 ${Math.round((d.duration_sec || 0) / 60)} 分`;
  meta.textContent = `${d.scan || '?'} → ${d.output || '?'} · 并发 ${d.workers || 1}`;

  const lines = [];
  if (d.parse_suspect) {
    lines.push('⚠ 日志解析可能失效：这次有影片开始处理，但成功和失败都是 0，请核对 JavSP.log 的措辞。');
  }
  if (d.failures && d.failures.length) {
    for (const f of d.failures) lines.push(`#${f.shard} ${f.file}\n    ${f.reason}`);
  } else {
    lines.push('本次没有失败项');
  }
  pre.textContent = lines.join('\n');
  pre.hidden = false;
}

export const actions = {
  'reports.refresh': () => load(),
  'reports.show': () => show(),
};
