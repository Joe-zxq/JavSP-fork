// 目录选择框：面板自己没有 GUI，弹框是后端起一个 tkinter 子进程做的。

import { api } from './api.js';
import { $ } from './dom.js';
import { toast, withBusy } from './ui.js';

/**
 * 弹目录选择框，选完写回目标输入框。
 * @param {string} kind 目标输入框的 id
 * @param {HTMLElement} btn 触发按钮（弹框期间不让重复点）
 */
export function browse(kind, btn) {
  return withBusy(btn, async () => {
    const input = $(kind);
    if (!input) return;
    const r = await api('/api/browse', { initial: input.value });
    if (r.__down) { toast(r.msg, 'error'); return; }
    if (r.path) input.value = r.path;
  });
}

export const actions = {
  // HTML 里写 data-action="browse" data-target="scan"
  browse: (ds, btn) => browse(ds.target, btn),
};
